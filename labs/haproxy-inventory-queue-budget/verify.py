from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import signal
import socket
import subprocess
import sys
from threading import Event, Lock, Thread
import time

BINARY, BASE = sys.argv[1], Path(sys.argv[2])
HOLD = Event()
SLOW = Event()
HOLD_RELEASE = Event()
SLOW_RELEASE = Event()
HITS = []
GUARD = Lock()


class Stock(BaseHTTPRequestHandler):
    def do_GET(self):
        with GUARD:
            HITS.append(self.path)
        if self.path == "/hold":
            HOLD.set()
            if not HOLD_RELEASE.wait(7):
                return
        elif self.path == "/slow":
            SLOW.set()
            if not SLOW_RELEASE.wait(7):
                return
        body = b"stock=2"
        try:
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *_args):
        pass


def get(port, path):
    con = HTTPConnection("127.0.0.1", port, timeout=7)
    start = time.monotonic()
    try:
        con.request("GET", path)
        response = con.getresponse()
        return response.status, response.read(), time.monotonic() - start
    finally:
        con.close()


def quote_paths():
    with GUARD:
        return HITS[:]


def verify(origin_port):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    config = BASE / "lab.cfg"
    config.write_text(f"""
global
    nbthread 1
defaults
    mode http
    timeout connect 800ms
    timeout client 6s
    timeout queue 500ms
    timeout server 2500ms
    retries 0
frontend edge
    bind 127.0.0.1:{port}
    default_backend inventory
backend inventory
    http-reuse never
    server lab 127.0.0.1:{origin_port} maxconn 1
""")
    args = [BINARY, "-f", str(config)]
    subprocess.run(args + ["-c"], timeout=5, check=True)
    with (BASE / "proxy.log").open("w+") as log:
        proc = subprocess.Popen(args + ["-db"], stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 5
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.04)
            else:
                log.seek(0)
                raise AssertionError(log.read())
            with ThreadPoolExecutor(max_workers=1) as pool:
                holder = pool.submit(get, port, "/hold")
                try:
                    assert HOLD.wait(2), "holder must reach stock service"
                    status, _, queued = get(port, "/never-entered")
                    assert status == 503 and quote_paths() == ["/hold"], (status, quote_paths())
                finally:
                    HOLD_RELEASE.set()
                assert holder.result(timeout=4)[:2] == (200, b"stock=2")
                slow = pool.submit(get, port, "/slow")
                try:
                    assert SLOW.wait(2), "slow request must reach stock service"
                    status, _, backend = slow.result(timeout=5)
                    assert status == 504 and quote_paths() == ["/hold", "/slow"], (status, quote_paths())
                    assert queued < backend, (queued, backend)
                finally:
                    SLOW_RELEASE.set()
                assert get(port, "/recovered")[:2] == (200, b"stock=2")
                assert quote_paths() == ["/hold", "/slow", "/recovered"], quote_paths()
                print(f"PASS HAProxy queue 503 ({queued:.3f}s), no origin call; server 504 ({backend:.3f}s), origin reached; recovery 200 stock=2")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


def stop(_signum, _frame):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, stop)
with ThreadingHTTPServer(("127.0.0.1", 0), Stock) as origin:
    worker = Thread(target=origin.serve_forever, kwargs={"poll_interval": .05})
    worker.start()
    try:
        verify(origin.server_port)
    finally:
        HOLD_RELEASE.set()
        SLOW_RELEASE.set()
        origin.shutdown()
        worker.join(timeout=3)
        assert not worker.is_alive()
