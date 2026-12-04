"""Verify an old origin response cannot replace a different cache key."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen


@contextmanager
def origin():
    old_read, release = Event(), Event()
    state = {"price": 199}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            value = state["price"]
            if self.path == "/batch?generation=17":
                old_read.set()
                if not release.wait(8):
                    self.send_error(500, "test barrier timed out")
                    return
            body = json.dumps([value, 259] if self.path.startswith("/batch") else [value]).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=60")
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, state, old_read, release
        finally:
            release.set()
            server.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


@contextmanager
def proxy(binary, root, origin_port):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    marker = secrets.token_hex(16)
    config = """
daemon off;
master_process off;
pid nginx.pid;
events {}
http {
  access_log off;
  proxy_cache_path cache keys_zone=products:1m inactive=2m;
  server {
    listen 127.0.0.1:PROXY_PORT;
    location = /ready { add_header X-Lab-Marker MARKER; empty_gif; }
    location / {
      proxy_pass http://127.0.0.1:ORIGIN_PORT;
      proxy_cache products;
      proxy_cache_key $scheme$proxy_host$request_uri;
      proxy_cache_valid 200 60s;
      add_header X-Lab-Cache $upstream_cache_status always;
    }
  }
}
"""
    (root / "nginx.conf").write_text(config.replace("PROXY_PORT", str(port))
                                    .replace("ORIGIN_PORT", str(origin_port))
                                    .replace("MARKER", marker))
    with (root / "nginx.log").open("w+") as log:
        proc = subprocess.Popen([binary, "-p", f"{root}/", "-e", "stderr", "-c", "nginx.conf"],
                                stdout=log, stderr=log)
        base = f"http://127.0.0.1:{port}"
        try:
            deadline = monotonic() + 8
            while monotonic() < deadline:
                if proc.poll() is not None:
                    log.seek(0)
                    raise AssertionError(log.read())
                try:
                    with urlopen(base + "/ready", timeout=.3) as response:
                        assert response.headers["X-Lab-Marker"] == marker, "wrong server on loopback"
                    break
                except (URLError, TimeoutError):
                    sleep(.05)
            else:
                raise AssertionError("NGINX did not start")
            yield base
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


def run(binary, tmp):
    with origin() as (origin_port, state, old_read, release), proxy(binary, tmp, origin_port) as base:
        def get(path):
            with urlopen(base + path, timeout=7) as r:
                return json.load(r), r.headers["X-Lab-Cache"]

        assert get("/single") == ([199], "MISS")
        assert get("/batch") == ([199, 259], "MISS")
        with ThreadPoolExecutor(max_workers=1) as pool:
            old = pool.submit(get, "/batch?generation=17")
            try:
                assert old_read.wait(3), "origin did not reach the barrier"
                state["price"] = 219  # cheapest eligible SKU was removed
                assert get("/single") == ([199], "HIT")
                assert get("/batch") == ([199, 259], "HIT")
                assert get("/single?generation=18") == ([219], "MISS")
                assert get("/batch?generation=18") == ([219, 259], "MISS")
            finally:
                release.set()
            assert old.result(timeout=4) == ([199, 259], "MISS")
        assert get("/batch?generation=17") == ([199, 259], "HIT")
        assert get("/batch?generation=18") == ([219, 259], "HIT")
        print("unversioned remains 199; late generation=17 remains 199; generation=18 HIT=219")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: verify.py /path/to/nginx")
    with TemporaryDirectory(prefix="nginx-recommendation-generation-") as work:
        root = Path(work)
        run(sys.argv[1], root)
    assert not root.exists()
