from collections import Counter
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

BINARY, BASE = sys.argv[1], Path(sys.argv[2])
FRESH, GRACE = 3, 7
OLD, NEW, UNAVAILABLE = b"description v1", b"description v2", b"upstream unavailable"


class Origin(BaseHTTPRequestHandler):
    def do_GET(self):
        with self.server.guard:
            self.server.hits[self.path] += 1
            mode = self.server.mode
        if mode == "down" and self.path == "/transport-description":
            # Close the request without sending any HTTP response headers.
            self.close_connection = True
            return
        if mode == "down":
            status, body = 503, UNAVAILABLE
        elif self.path in ("/description", "/transport-description"):
            status, body = 200, OLD if mode == "old" else NEW
        else:
            assert self.path == "/stock"
            status, body = 200, b"stock=7" if mode == "old" else b"stock=2"
        self.send_response(status)
        if self.path in ("/description", "/transport-description") and status == 200:
            self.send_header("Cache-Control", f"public, max-age={FRESH}, stale-if-error={GRACE}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def get(port, path):
    con = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        con.request("GET", path)
        response = con.getresponse()
        return response.status, response.getheader("X-Lab-Cache"), response.read()
    finally:
        con.close()


@contextmanager
def edge(origin_port):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    (BASE / "html").mkdir()
    (BASE / "html" / "ready").write_bytes(b"nginx-stale-deadline")
    template = Path(__file__).with_name("nginx.conf.template").read_text()
    (BASE / "nginx.conf").write_text(template.replace("__EDGE__", str(port))
                                    .replace("__ORIGIN__", str(origin_port)))
    args = [BINARY, "-p", str(BASE) + "/", "-e", "stderr", "-c", "nginx.conf"]
    subprocess.run(args + ["-t"], check=True, timeout=5)
    with (BASE / "nginx.log").open("w+") as log:
        proc = subprocess.Popen(args, stdout=log, stderr=log)
        try:
            limit = time.monotonic() + 5
            while proc.poll() is None and time.monotonic() < limit:
                try:
                    if get(port, "/ready") == (200, None, b"nginx-stale-deadline"):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                log.seek(0)
                raise AssertionError(log.read())
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


def sleep_until(start, elapsed):
    time.sleep(max(0, start + elapsed - time.monotonic()))


def exercise(origin, port):
    with origin.guard:
        origin.mode = "old"
    started = time.monotonic()
    for path in ("/header-503", "/directive", "/header-disconnect"):
        assert get(port, path) == (200, "MISS", OLD), path
        assert get(port, path) == (200, "HIT", OLD), path
    assert get(port, "/stock") == (200, None, b"stock=7")
    with origin.guard:
        assert origin.hits == {"/description": 2, "/transport-description": 1, "/stock": 1}, origin.hits
        origin.mode = "down"
    sleep_until(started, FRESH + 1.5)
    http, direct, disconnect = (get(port, p) for p in ("/header-503", "/directive", "/header-disconnect"))
    print(f"within {time.monotonic()-started:.2f}s: header-503={http[:2]}, directive={direct[:2]}, disconnect={disconnect[:2]}")
    assert http == (503, "EXPIRED", UNAVAILABLE), http
    assert direct == (200, "STALE", OLD), direct
    assert disconnect == (200, "STALE", OLD), disconnect
    assert get(port, "/stock") == (503, None, UNAVAILABLE)
    with origin.guard:
        assert origin.hits == {"/description": 4, "/transport-description": 2, "/stock": 2}, origin.hits
    sleep_until(started, FRESH + GRACE + 2)
    http, direct, disconnect = (get(port, p) for p in ("/header-503", "/directive", "/header-disconnect"))
    print(f"beyond {time.monotonic()-started:.2f}s: header-503={http[:2]}, directive={direct[:2]}, disconnect={disconnect[:2]}")
    assert http == (503, "EXPIRED", UNAVAILABLE), http
    assert direct == (200, "STALE", OLD), direct
    assert disconnect[:2] == (502, "EXPIRED") and OLD not in disconnect[2], disconnect
    assert get(port, "/stock") == (503, None, UNAVAILABLE)
    with origin.guard:
        assert origin.hits == {"/description": 6, "/transport-description": 3, "/stock": 3}, origin.hits
        origin.mode = "new"
    for path in ("/header-503", "/directive", "/header-disconnect"):
        assert get(port, path) == (200, "EXPIRED", NEW), path
    assert get(port, "/stock") == (200, None, b"stock=2")
    with origin.guard:
        assert origin.hits == {"/description": 8, "/transport-description": 4, "/stock": 4}, origin.hits
    print("PASS recovery: description v2 on all three routes, live stock=2, origin 8/4/4")


def stop(_signum, _frame):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, stop)
with ThreadingHTTPServer(("127.0.0.1", 0), Origin) as server:
    server.guard, server.hits = threading.Lock(), Counter()
    worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    worker.start()
    try:
        with edge(server.server_port) as port:
            exercise(server, port)
    finally:
        server.shutdown()
        worker.join(timeout=3)
        assert not worker.is_alive()
