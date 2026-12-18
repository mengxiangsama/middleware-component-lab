"""NGINX cache lock timeout trades shorter waiting for extra uncached origin requests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Event, Lock, Thread

from verify import nginx, port, request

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
                    assert first_read.wait(timeout=2), "first request never reached origin"
                    assert request(proxy, ROUTE) == (200, "MISS", AFTER)
                    assert not leader.done() and hits == 2
                    # If the timeout response had filled the key, this would be HIT.
                    assert request(proxy, ROUTE) == (200, "MISS", AFTER)
                    assert not leader.done() and hits == 3
                finally:
                    release.set()
                assert leader.result(timeout=4) == (200, "MISS", BEFORE)
                assert request(proxy, ROUTE) == (200, "HIT", BEFORE)
                assert hits == 3
                print("PASS two timeouts returned 21900 MISS before first filled; no timeout response cached")
                print("PASS original fill returned 19900; warm request HIT 19900; exactly 3 origin reads")
        finally:
            release.set()
            origin.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default="nginx")
    binary = shutil.which(parser.parse_args().nginx)
    if not binary:
        parser.error("NGINX executable not found")
    subprocess.run([binary, "-v"], check=True, timeout=3)
    exercise(binary)
