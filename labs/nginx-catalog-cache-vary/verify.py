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
fixed = threading.Event()
CATALOG = "/release/catalog.csv"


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
        if self.path.startswith("/good/") or (self.path == CATALOG and fixed.is_set()):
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
def nginx(backend_port, *, fresh_key=False, bypass=False, no_store=False):
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        nginx_port = candidate.getsockname()[1]
    (base / "html").mkdir(exist_ok=True)
    (base / "html" / "ready").write_bytes(b"cache-vary-lab")
    template = Path(__file__).with_name("nginx.conf.template").read_text()
    marker = "proxy_cache public_catalog;"
    assert template.count(marker) == 1
    directives = [marker]
    if fresh_key:
        directives.append('proxy_cache_key "catalog-v2|$scheme|$proxy_host|$request_uri";')
    if bypass:
        directives.append("proxy_cache_bypass 1;")
    if no_store:
        directives.append("proxy_no_cache 1;")
    template = template.replace(marker, "\n            ".join(directives))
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
            print(f"nginx pid={proc.pid}")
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
    assert (status, vary, returned) == (200, "Accept-Encoding", expected_encoding)
    assert hit in (("MISS", "HIT") if cache == "either" else (cache,)), (encoding, hit, cache)
    assert raw == (COMPRESSED if expected_encoding else CSV_BODY)
    body = gzip.decompress(raw) if returned == "gzip" else raw
    assert body == CSV_BODY
    rows = list(csv.DictReader(body.decode().splitlines()))
    assert [(row["sku"], int(row["units"])) for row in rows] == [("000021", 2), ("000038", 5)]
    return hit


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


def rollout(upstream):
    # Keep the origin, request URI and disk cache unchanged across proxy restarts.
    with nginx(upstream) as port:
        assert request(port, CATALOG, "gzip") == (200, "MISS", None, "gzip", COMPRESSED)
        fixed.set()
        check_good(upstream, CATALOG, "identity", None)
        check_good(upstream, CATALOG, "gzip", None)
        poisoned = (200, "HIT", None, "gzip", COMPRESSED)
        assert request(port, CATALOG) == poisoned

    with nginx(upstream) as port:
        assert request(port, CATALOG) == poisoned
    with guard:
        assert calls[CATALOG, "identity"] == 1 and calls[CATALOG, "gzip"] == 2

    with nginx(upstream, fresh_key=True) as port:
        for cache in ("MISS", "HIT"):
            for encoding in ("identity", "gzip"):
                check_good(port, CATALOG, encoding, cache)

    # A config rollback can expose the old object again before expiry.
    with nginx(upstream) as port:
        assert request(port, CATALOG) == poisoned
    with nginx(upstream, fresh_key=True) as port:
        expected = {"gzip": 3, "identity": 2}  # Includes the two direct requests.
        sequence = []
        for encoding in ("gzip", "gzip", "identity", "gzip", "identity", "gzip"):
            hit = check_good(port, CATALOG, encoding, "either")
            expected[encoding] += int(hit == "MISS")
            sequence.append(hit)
            with guard:
                assert all(calls[CATALOG, key] == count for key, count in expected.items())
        assert sequence[-2:] == ["HIT", "HIT"]
        print("resume:", *sequence)
    print("rollout: fixed-origin=ok restart=stale v2=MISS/HIT rollback=stale restored=ok units=7")


def emergency(upstream):
    # rollout left a bad default-key entry but a corrected origin.
    warm = CATALOG
    write_probe = "/good/write-probe.csv"
    cold = "/good/uncached.csv"
    poisoned = (200, "HIT", None, "gzip", COMPRESSED)
    with guard:
        before = calls[warm, "identity"]
    with nginx(upstream, no_store=True) as port:
        assert request(port, warm) == poisoned
    with guard:
        assert calls[warm, "identity"] == before

    with nginx(upstream, bypass=True) as port:
        check_good(port, write_probe, "identity", "BYPASS")
    with nginx(upstream) as port:
        check_good(port, write_probe, "identity", "HIT")
    with guard:
        assert calls[write_probe, "identity"] == 1

    with nginx(upstream, bypass=True, no_store=True) as port:
        for _ in range(2):
            check_good(port, warm, "identity", "BYPASS")
            check_good(port, cold, "gzip", "BYPASS")
    with guard:
        assert calls[warm, "identity"] == before + 2
        assert calls[cold, "gzip"] == 2

    with nginx(upstream) as port:
        assert request(port, warm) == poisoned
        check_good(port, cold, "gzip", "MISS")
        check_good(port, cold, "gzip", "HIT")
    with guard:
        assert calls[warm, "identity"] == before + 2
        assert calls[cold, "gzip"] == 3
    print("no-store-only=stale bypass-only=saved both=4/4-origin restore=old-HIT,new-MISS/HIT")


if not __debug__:
    raise RuntimeError("assertions required")


with ThreadingHTTPServer(("127.0.0.1", 0), Origin) as backend:
    thread = threading.Thread(target=backend.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        with nginx(backend.server_port) as port:
            exercise(port, backend.server_port)
        rollout(backend.server_port)
        emergency(backend.server_port)
    finally:
        backend.shutdown()
        thread.join(timeout=3)
        assert not thread.is_alive()
