"""NGINX cache lock timeout trades shorter waiting for extra uncached origin requests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Event, Lock, Thread

from verify import nginx, port, request, require

ROUTE = "/public/catalog/SKU-100"
BEFORE = b'{"sku":"SKU-100","public_price_cents":19900}'
AFTER = b'{"sku":"SKU-100","public_price_cents":21900}'


def exercise(binary):
    first_read = Event()
    release = Event()
    hit_lock = Lock()
    hits = 0

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal hits
            if self.path != ROUTE:
                self.send_error(404)
                return
            with hit_lock:
                hits += 1
                first = hits == 1
            payload = BEFORE if first else AFTER
            if first:
                first_read.set()
                if not release.wait(timeout=6):
                    self.send_error(504)
                    return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    def expect(proxy, status, body, count):
        result = request(proxy, ROUTE)
        require(result == (200, status, body), result)
        require(hits == count, f"expected {count} origin reads, got {hits}")

    with (tempfile.TemporaryDirectory(prefix="nginx-cache-timeout-") as work,
          ThreadingHTTPServer(("127.0.0.1", 0), Origin) as origin):
        thread = Thread(target=origin.serve_forever)
        thread.start()
        try:
            proxy = port()
            with (nginx(binary, Path(work), proxy, origin.server_port, "on", age="20s", timeout="150ms"),
                  ThreadPoolExecutor(max_workers=1) as clients):
                leader = clients.submit(request, proxy, ROUTE)
                try:
                    require(first_read.wait(timeout=2), "first request never reached origin")
                    # If the timeout response had filled the key, the second read would be HIT.
                    for count in (2, 3):
                        expect(proxy, "MISS", AFTER, count)
                        require(not leader.done(), "original fill finished too soon")
                finally:
                    release.set()
                original = leader.result(timeout=4)
                require(original == (200, "MISS", BEFORE), original)
                expect(proxy, "HIT", BEFORE, 3)
                print("PASS two timeouts returned 21900 MISS before first filled; no timeout response cached")
                print("PASS original fill returned 19900; warm request HIT 19900; exactly 3 origin reads")
        finally:
            release.set()
            origin.shutdown()
            thread.join(timeout=3)
            require(not thread.is_alive(), "origin still running")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default="nginx")
    binary = shutil.which(parser.parse_args().nginx)
    if not binary:
        parser.error("NGINX executable not found")
    subprocess.run([binary, "-v"], check=True, timeout=3)
    exercise(binary)
