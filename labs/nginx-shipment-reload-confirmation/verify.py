import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import time


def listener():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


def eventually(check):
    deadline = time.monotonic() + 9
    last = None
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (OSError, http.client.HTTPException) as exc:
            last = exc
        time.sleep(0.05)
    raise AssertionError(f"condition did not become true: {last}")


def response(port):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", "/shipment.json", headers={"Connection": "close"})
        result = client.getresponse()
        return result.status, json.loads(result.read())
    finally:
        client.close()


def main():
    bin_path = shutil.which(os.environ.get("NGINX_BIN", "nginx"))
    if not bin_path:
        raise SystemExit("Set NGINX_BIN to a local nginx executable.")
    nginx = str(Path(bin_path).resolve())
    v1 = {"release": "v1", "tracking": "000021", "units": 4}
    v2 = {"release": "v2", "tracking": "000021", "units": 7}
    with tempfile.TemporaryDirectory(prefix="nginx-shipment-reload-") as tmp, listener() as held:
        root = Path(tmp)
        (root / "logs").mkdir()
        for name, shipment in (("v1", v1), ("v2", v2)):
            (root / name).mkdir()
            (root / name / "shipment.json").write_text(json.dumps(shipment), encoding="utf-8")
        held.listen()
        alternate = held.getsockname()[1]
        with listener() as free:
            primary = free.getsockname()[1]

        config = root / "nginx.conf"
        def write_config(release, extra=""):
            config.write_text(f"""
worker_processes 1;
pid logs/nginx.pid;
error_log logs/error.log notice;
events {{ worker_connections 64; }}
http {{
    access_log off;
    default_type application/json;
    server {{
        listen 127.0.0.1:{primary};
        {extra}
        root {release};
    }}
}}
""", encoding="utf-8")

        write_config("v1")
        command = [nginx, "-p", tmp + "/", "-c", "nginx.conf"]
        with (root / "console.log").open("wb") as console:
            master = subprocess.Popen(command + ["-g", "daemon off;"], stdout=console, stderr=console)
            try:
                eventually(lambda: response(primary) == (200, v1))
                print("before:", response(primary), flush=True)
                write_config("v2", f"listen 127.0.0.1:{alternate};")
                candidate = config.read_bytes()
                check = subprocess.run(command + ["-t"], capture_output=True, timeout=5)
                print("nginx -t with occupied additional port:", check.returncode, flush=True)
                assert check.returncode == 0, check.stderr.decode(errors="replace")
                reload = subprocess.run(command + ["-s", "reload"], capture_output=True, timeout=5)
                print("nginx -s reload with occupied additional port:", reload.returncode, flush=True)
                assert reload.returncode == 0, reload.stderr.decode(errors="replace")
                error = root / "logs/error.log"
                eventually(lambda: "still could not bind()" in error.read_text())
                previous = response(primary)
                assert previous == (200, v1), previous
                assert f"bind() to 127.0.0.1:{alternate} failed" in error.read_text()
                print("after rejected reload, fresh connection:", previous, flush=True)

                held.close()
                assert config.read_bytes() == candidate
                subprocess.run(command + ["-s", "reload"], check=True, capture_output=True, timeout=5)
                eventually(lambda: response(primary) == (200, v2) and response(alternate) == (200, v2))
                print("after accepted reload, original and new ports:", response(primary), response(alternate), flush=True)
            finally:
                if master.poll() is None:
                    master.send_signal(signal.SIGQUIT)
                    try:
                        master.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        master.terminate()
                        master.wait(timeout=3)


if __name__ == "__main__":
    main()
