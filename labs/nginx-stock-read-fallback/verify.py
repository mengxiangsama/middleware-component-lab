"""Verify read-only NGINX fallback on two isolated loopback stock origins."""
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import signal
import socket
import subprocess
import sys
from threading import Thread
import time


def exit_on_term(*_):
    raise SystemExit(143)


signal.signal(signal.SIGTERM, exit_on_term)


class Stock(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.hits += 1
        status = self.server.code
        body = (f"{self.server.name} stock=7" if status == 200 else
                f"{self.server.name} temporarily unavailable").encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@contextmanager
def local_origin(name, handler=Stock):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.name, server.code, server.hits = name, 200, 0
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(timeout=3)
            assert not worker.is_alive()


def get(port, path):
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET", path)
        reply = conn.getresponse()
        return reply.status, reply.getheader("X-Lab-Attempts"), reply.read()
    finally:
        conn.close()


@contextmanager
def proxy(binary, root, first, backup, template="nginx.conf.template"):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (root / "logs").mkdir()
    (root / "html").mkdir()
    (root / "html" / "ready").write_text("read-retry-ready")
    cfg = Path(__file__).with_name(template).read_text()
    for name, value in [("EDGE", port), ("PRIMARY", first), ("BACKUP", backup)]:
        cfg = cfg.replace(f"__{name}__", str(value))
    (root / "nginx.conf").write_text(cfg)
    argv = [binary, "-p", str(root) + "/", "-e", "stderr", "-c", "nginx.conf"]
    subprocess.run(argv + ["-t"], check=True, timeout=5)
    with (root / "edge.log").open("w+") as log:
        proc = subprocess.Popen(argv, stdout=log, stderr=log)
        try:
            until = time.monotonic() + 6
            while proc.poll() is None and time.monotonic() < until:
                try:
                    if get(port, "/ready") == (200, None, b"read-retry-ready"):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                log.seek(0)
                raise AssertionError("NGINX did not start: " + log.read())
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


def run(binary, root):
    with local_origin("primary") as a, local_origin("backup") as b:
        with proxy(binary, root, a.server_port, b.server_port) as p:
            assert get(p, "/stock") == (200, "200", b"primary stock=7")
            assert (a.hits, b.hits) == (1, 0)
            a.code = 503
            # 503 without explicit retry stays 503.
            assert get(p, "/no-fallback") == (503, "503", b"primary temporarily unavailable")
            assert (a.hits, b.hits) == (2, 0)
            assert get(p, "/stock") == (200, "503, 200", b"backup stock=7")
            assert (a.hits, b.hits) == (3, 1)
            b.code = 503
            assert get(p, "/stock") == (503, "503, 503", b"backup temporarily unavailable")
            assert (a.hits, b.hits) == (4, 2)
            print("healthy=[200]; without_retry=[503]; fallback=[503,200] stock=7; both_failed=[503,503] status=503")


if __name__ == "__main__":
    run(str(Path(sys.argv[1]).resolve()), Path(sys.argv[2]).resolve())
