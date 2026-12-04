import argparse
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent


class Replica:
    def __init__(self, name, version, healthy=True):
        self.name = name
        self.lock = threading.Lock()
        self.version = version
        self.healthy = healthy

    def set(self, *, version, healthy=True):
        with self.lock:
            self.version, self.healthy = version, healthy

    def status(self):
        with self.lock:
            return self.healthy and self.version >= 17, self.version


@contextmanager
def origin(replica):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            ready, version = replica.status()
            if self.path == "/ready":
                payload, status = b"", (200 if ready else 503)
            elif self.path == "/stock":
                payload = json.dumps({"node": replica.name, "version": version,
                                      "remaining": 6 if ready else None}).encode()
                status = 200 if ready else 503
            else:
                payload, status = b"", 404
            self.send_response(status)
            self.send_header("Content-Length", str(len(payload)))
            try:
                self.end_headers()
                if payload:
                    self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                return

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .05})
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(timeout=3)
            if thread.is_alive():
                raise AssertionError("origin did not stop")


def get(port):
    conn = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", "/stock")
        response = conn.getresponse()
        raw = response.read()
        try:
            payload = json.loads(raw)
        except (UnicodeError, json.JSONDecodeError):
            payload = None
        return response.status, payload
    finally:
        conn.close()


def until(condition, port, proxy_process):
    deadline = time.monotonic() + 5
    last = None
    while time.monotonic() < deadline:
        if proxy_process.poll() is not None:
            raise AssertionError(f"HAProxy exited: {proxy_process.returncode}")
        try:
            last = get(port)
        except (OSError, HTTPException):
            time.sleep(.05)
            continue
        if condition(last):
            return last
        time.sleep(.05)
    raise AssertionError(f"timeout waiting for route, last response={last}")


def verify(binary):
    normal = Replica("normal", 17)
    standby = Replica("standby", 17)
    with tempfile.TemporaryDirectory() as root, origin(normal) as normal_port, origin(standby) as standby_port:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            front = free.getsockname()[1]
        cfg = (HERE / "haproxy.cfg.template").read_text()
        for symbol, port in [("PROXY", front), ("PRIMARY", normal_port), ("STANDBY", standby_port)]:
            cfg = cfg.replace(f"__{symbol}__", str(port))
        path = Path(root) / "haproxy.cfg"
        path.write_text(cfg)
        subprocess.run([binary, "-c", "-f", path], check=True, timeout=4)
        with (Path(root) / "haproxy.log").open("w+") as log:
            process = subprocess.Popen([binary, "-db", "-f", path], stdout=log, stderr=log)
            try:
                expect_node = lambda node: (
                    lambda result: result == (200, {"node": node, "version": 17, "remaining": 6})
                )
                until(expect_node("normal"), front, process)
                if not all(expect_node("normal")(get(front)) for _ in range(5)):
                    raise AssertionError("ready standby must not receive normal reads")
                print("both ready: primary (version 17, stock 6)")

                standby.set(version=16)
                normal.set(version=17, healthy=False)
                until(lambda result: result == (503, None), front, process)
                print("primary unavailable; replica behind: HAProxy 503")

                standby.set(version=17)
                until(expect_node("standby"), front, process)
                print("standby catches up: standby (version 17, stock 6)")

                normal.set(version=17)
                until(expect_node("normal"), front, process)
                print("primary recovers: primary (version 17, stock 6)")
            except BaseException:
                log.seek(0)
                print(log.read())
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--haproxy", default="haproxy")
    binary = shutil.which(parser.parse_args().haproxy)
    if not binary:
        parser.error("HAProxy executable not found")
    subprocess.run([binary, "-v"], check=True, timeout=3)
    verify(binary)
