from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from threading import Thread
import time
from urllib.parse import parse_qs, urlsplit

BASE = Path(__file__).with_name("Caddyfile").read_text()
SEEN = []


class Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        SEEN.append(self.path)
        parsed = urlsplit(self.path)
        if parsed.path == "/shipments/000021" and parse_qs(parsed.query) == {"dock": ["east"]}:
            body = {"from": "shipping", "tracking": "000021", "dock": "east", "units": 7}
        else:
            body = {"from": "landing"}  # mimics a catch-all that also returns 200
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def get(port, path):
    conn = HTTPConnection("127.0.0.1", port, timeout=0.6)
    try:
        conn.request("GET", path)
        res = conn.getresponse()
        return res.status, res.read()
    finally:
        conn.close()


@contextmanager
def run(binary, backend, conf, tmp):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    env = {**os.environ, "LAB_FRONT": f"127.0.0.1:{port}",
           "LAB_UPSTREAM": f"127.0.0.1:{backend}",
           "XDG_DATA_HOME": str(tmp / "data"), "XDG_CONFIG_HOME": str(tmp / "config")}
    config = tmp / "Caddyfile"
    config.write_text(conf)
    with (tmp / "caddy.log").open("w") as out:
        proc = subprocess.Popen([binary, "run", "--config", config, "--adapter", "caddyfile"],
                                env=env, stdout=out, stderr=out)
        try:
            limit = time.monotonic() + 5
            while time.monotonic() < limit and proc.poll() is None:
                try:
                    if get(port, "/health-probe")[0] == 404:
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                raise AssertionError((tmp / "caddy.log").read_text())
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)


def verify(binary):
    with tempfile.TemporaryDirectory(prefix="caddy-shipment-path-") as name:
        with ThreadingHTTPServer(("127.0.0.1", 0), Upstream) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            want = {"from": "shipping", "tracking": "000021", "dock": "east", "units": 7}
            external = "/shipping/shipments/000021?dock=east"
            try:
                with run(binary, server.server_port, BASE.replace("handle_path", "handle", 1), Path(name)) as port:
                    status, body = get(port, external)
                    assert status == 200 and json.loads(body) == {"from": "landing"}
                with run(binary, server.server_port, BASE, Path(name)) as port:
                    status, body = get(port, external)
                    assert status == 200 and json.loads(body) == want
                    assert get(port, "/shipping")[0] == 404
                    assert get(port, "/shipping-next/shipments/000021?dock=east")[0] == 404
                assert SEEN == [external, "/shipments/000021?dock=east"], SEEN
            finally:
                server.shutdown()
                worker.join(timeout=2)
        print("handle: HTTP 200 but upstream landing; handle_path: 000021/east/7")
        print("prefix removed, query preserved; bare prefix and sibling not forwarded")


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve()
    print(subprocess.check_output([binary, "version"], text=True, timeout=4).strip())
    verify(binary)
