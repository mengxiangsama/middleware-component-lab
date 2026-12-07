import argparse
import csv
import gzip
import http.client
import io
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

OLD = b"tracking_number,quantity\n000021,2\n"
NEW = OLD + b"000038,5\n"


def summarize(data):
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    return [row["tracking_number"] for row in rows], sum(int(row["quantity"]) for row in rows)


def request(port, accept):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", "/shipment.csv", headers={"Accept-Encoding": accept})
        response = client.getresponse()
        encoding = response.getheader("Content-Encoding", "identity")
        vary = response.getheader("Vary", "").lower().replace(" ", "").split(",")
        body = response.read()
        assert response.status == 200 and "accept-encoding" in vary, (response.status, vary)
        return encoding, gzip.decompress(body) if encoding == "gzip" else body
    finally:
        client.close()


def check(port, label, accept, expected_encoding, expected_csv):
    encoding, raw = request(port, accept)
    assert (encoding, raw) == (expected_encoding, expected_csv), (encoding, raw)
    ids, units = summarize(raw)
    print(f"{label}: accept={accept}, encoding={encoding}, ids={ids}, units={units}")


def main(binary):
    binary = str(Path(binary).resolve())
    print(subprocess.check_output([binary, "version"], text=True, timeout=5).strip())
    config = Path(__file__).with_name("Caddyfile").resolve()
    with tempfile.TemporaryDirectory(prefix="caddy-shipment-") as area:
        temp = Path(area)
        public = temp / "public"
        public.mkdir()
        plain, sidecar = public / "shipment.csv", public / "shipment.csv.gz"
        plain.write_bytes(OLD)
        sidecar.write_bytes(gzip.compress(OLD, mtime=0))
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        env = {
            **os.environ, "LAB_PORT": str(port), "LAB_ROOT": str(public),
            "HOME": str(temp), "XDG_DATA_HOME": str(temp / "data"),
            "XDG_CONFIG_HOME": str(temp / "config"),
        }
        with (temp / "server.log").open("w+") as log:
            process = subprocess.Popen(
                [binary, "run", "--config", str(config), "--adapter", "caddyfile"],
                cwd=temp, env=env, stdout=log, stderr=log,
            )
            try:
                until = time.monotonic() + 8
                while True:
                    if process.poll() is not None or time.monotonic() >= until:
                        log.seek(0)
                        raise RuntimeError(f"Caddy did not start: {log.read()}")
                    try:
                        request(port, "identity")
                        break
                    except (OSError, http.client.HTTPException):
                        time.sleep(0.05)
                check(port, "before", "identity", "identity", OLD)
                check(port, "before", "gzip", "gzip", OLD)

                plain.write_bytes(NEW)
                check(port, "only CSV updated", "identity", "identity", NEW)
                check(port, "only CSV updated", "gzip", "gzip", OLD)

                sidecar.unlink()
                check(port, "sidecar removed", "gzip", "identity", NEW)

                sidecar.write_bytes(gzip.compress(NEW, mtime=0))
                check(port, "sidecar re-generated", "gzip", "gzip", NEW)
                check(port, "sidecar re-generated", "identity", "identity", NEW)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)
    print("PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--caddy", required=True, help="path to the Caddy executable")
    main(parser.parse_args().caddy)
