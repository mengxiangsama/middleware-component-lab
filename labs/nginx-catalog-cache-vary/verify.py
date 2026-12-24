from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from collections import Counter
import csv
import gzip
import signal
import socket
import subprocess
import sys
import threading
import time

binary = sys.argv[1]
base = Path(sys.argv[2])
CSV_BODY = "sku,name,units\n000021,球星卡,2\n000038,卡套,5\n".encode()
COMPRESSED = gzip.compress(CSV_BODY, mtime=0)
guard = threading.Lock()
calls = Counter()


def stop(_signum, _frame):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, stop)


class Origin(BaseHTTPRequestHandler):
    def do_GET(self):
        encoding = self.headers.get("Accept-Encoding")
        with guard:
            calls[self.path, encoding] += 1
        # The fixture understands only the two exact request header values under test.
        is_gzip = encoding == "gzip"
        body = COMPRESSED if is_gzip else CSV_BODY
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if is_gzip:
            self.send_header("Content-Encoding", "gzip")
        if self.path.startswith("/good/"):
            self.send_header("Vary", "Accept-Encoding")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def request(port, path, encoding="identity"):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path, headers={"Accept-Encoding": encoding})
        response = conn.getresponse()
        return (response.status, response.getheader("X-Lab-Cache"),
                response.getheader("Vary"), response.getheader("Content-Encoding"),
                response.read())
    finally:
        conn.close()


@contextmanager
def nginx(backend_port):
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        nginx_port = candidate.getsockname()[1]
    (base / "html").mkdir()
    (base / "html" / "ready").write_bytes(b"cache-vary-lab")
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
                    if request(nginx_port, "/ready") == (200, None, None, None, b"cache-vary-lab"):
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


def check_good(port, path, encoding, cache):
    status, hit, vary, returned, raw = request(port, path, encoding)
    expected_encoding = "gzip" if encoding == "gzip" else None
    assert (status, hit, vary, returned) == (200, cache, "Accept-Encoding", expected_encoding)
    assert raw == (COMPRESSED if expected_encoding else CSV_BODY)
    body = gzip.decompress(raw) if returned == "gzip" else raw
    assert body == CSV_BODY
    rows = list(csv.DictReader(body.decode().splitlines()))
    assert [(row["sku"], int(row["units"])) for row in rows] == [("000021", 2), ("000038", 5)]


def exercise(port, upstream):
    bad = "/bad/catalog.csv"
    # Direct origin gives correct gzip / plain bytes, but omits Vary.
    assert request(upstream, bad, "gzip") == (200, None, None, "gzip", COMPRESSED)
    assert request(upstream, bad) == (200, None, None, None, CSV_BODY)
    assert request(port, bad, "gzip") == (200, "MISS", None, "gzip", COMPRESSED)
    assert request(port, bad) == (200, "HIT", None, "gzip", COMPRESSED)
    with guard:
        assert calls[(bad, "identity")] == 1  # Only direct origin; proxy never asked.
    print("missing Vary: identity request got cached gzip despite HTTP 200")

    for number, encodings in enumerate((("gzip", "identity"), ("identity", "gzip")), 1):
        path = f"/good/catalog.csv?v={number}"
        for encoding in encodings:
            check_good(port, path, encoding, "MISS")
        for encoding in reversed(encodings):
            check_good(port, path, encoding, "HIT")
        with guard:
            assert all(calls[(path, encoding)] == 1 for encoding in encodings)
        print(f"Vary: {encodings}; both MISS then HIT; exact SKUs 000021/000038, 7 units")


with ThreadingHTTPServer(("127.0.0.1", 0), Origin) as backend:
    thread = threading.Thread(target=backend.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        with nginx(backend.server_port) as port:
            exercise(port, backend.server_port)
    finally:
        backend.shutdown()
        thread.join(timeout=3)
        assert not thread.is_alive()
