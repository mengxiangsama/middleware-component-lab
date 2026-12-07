from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time

binary = sys.argv[1]
base = Path(sys.argv[2])
state = {"available": True, "version": "v1", "units": 7}
guard = threading.Lock()


def stop(_signum, _frame):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, stop)


class Origin(BaseHTTPRequestHandler):
    def do_GET(self):
        with guard:
            current = dict(state)
        if not current["available"]:
            code, body = 503, b"upstream unavailable"
        elif self.path == "/catalog":
            code, body = 200, ("public catalog " + current["version"]).encode()
        elif self.path == "/stock":
            code, body = 200, f"available units={current['units']}".encode()
        else:
            code, body = 404, b"not found"
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def request(port, path):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path)
        r = conn.getresponse()
        return r.status, r.getheader("X-Lab-Cache"), r.read()
    finally:
        conn.close()


@contextmanager
def nginx(backend_port):
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        nginx_port = candidate.getsockname()[1]
    (base / "html").mkdir()
    (base / "html" / "ready").write_bytes(b"cache-stale-lab")
    template = Path(__file__).with_name("nginx.conf.template").read_text()
    (base / "nginx.conf").write_text(template.replace("__PROXY__", str(nginx_port))
                                           .replace("__ORIGIN__", str(backend_port)))
    args = [binary, "-p", str(base) + "/", "-e", "stderr", "-c", "nginx.conf"]
    subprocess.run(args + ["-t"], check=True, timeout=5)
    with (base / "nginx.log").open("w+") as log:
        proc = subprocess.Popen(args, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 5
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    if request(nginx_port, "/ready") == (200, None, b"cache-stale-lab"):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                log.seek(0)
                raise AssertionError(log.read())
            yield nginx_port
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


with ThreadingHTTPServer(("127.0.0.1", 0), Origin) as backend:
    thread = threading.Thread(target=backend.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        with nginx(backend.server_port) as port:
            assert request(port, "/catalog") == (200, "MISS", b"public catalog v1")
            assert request(port, "/catalog") == (200, "HIT", b"public catalog v1")
            assert request(port, "/stock") == (200, None, b"available units=7")
            with guard:
                state.update(available=False, version="v2", units=2)
            assert request(backend.server_port, "/catalog")[0] == 503
            time.sleep(2.2)
            assert request(port, "/catalog") == (200, "STALE", b"public catalog v1")
            assert request(port, "/stock") == (503, None, b"upstream unavailable")
            with guard:
                state["available"] = True
            assert request(port, "/catalog") == (200, "EXPIRED", b"public catalog v2")
            assert request(port, "/catalog") == (200, "HIT", b"public catalog v2")
            assert request(port, "/stock") == (200, None, b"available units=2")
    finally:
        backend.shutdown()
        thread.join(timeout=3)
        assert not thread.is_alive()

print("PASS NGINX: public catalog served STALE on 503, stock failed closed, recovery returned catalog v2 and stock=2")
