from contextlib import ExitStack
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from time import monotonic, sleep


def scenario(binary, scratch, guarded):
    calls = {"POST": 0, "GET": 0}
    writes = []
    guard = Lock()

    class Upstream(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_):
            pass

        def handle_operation(self):
            method = self.command
            request = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            with guard:
                calls[method] += 1
                attempt = calls[method]
                if method == "POST":
                    writes.append(request.decode("ascii"))
            payload = b"try later" if attempt == 1 else b"ok"
            self.send_response(503 if attempt == 1 else 200)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                # A 503 retry may close the upstream connection before reading the discarded body.
                if attempt != 1:
                    raise

        do_POST = handle_operation
        do_GET = handle_operation

    with ExitStack() as stack:
        origin = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Upstream))
        worker = Thread(target=origin.serve_forever, daemon=True)
        worker.start()
        stack.callback(worker.join, 3)
        stack.callback(origin.shutdown)
        with socket.socket() as check:
            check.bind(("127.0.0.1", 0))
            port = check.getsockname()[1]
        config = scratch / f"{guarded}.cfg"
        rules = "    http-request disable-l7-retry if METH_POST\n" if guarded else ""
        config.write_text(f"""global
    maxconn 64
    nbthread 2
defaults
    mode http
    timeout connect 2s
    timeout client 3s
    timeout server 3s
    retries 1
    retry-on 503
    option http-buffer-request
frontend ingress
    bind 127.0.0.1:{port}
{rules}    default_backend app
backend app
    server origin 127.0.0.1:{origin.server_port}
""")
        subprocess.run([binary, "-c", "-f", config], check=True, timeout=6)
        with (scratch / f"{guarded}.log").open("w") as out:
            proxy = subprocess.Popen([binary, "-db", "-f", config], stdout=out, stderr=out)
            try:
                end = monotonic() + 8
                while monotonic() < end:
                    if proxy.poll() is not None:
                        raise RuntimeError("isolated HAProxy stopped")
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=.3):
                            break
                    except OSError:
                        sleep(.06)
                else:
                    raise TimeoutError("HAProxy did not become ready")

                def fetch(method, path, payload=None):
                    connection = HTTPConnection("127.0.0.1", port, timeout=4)
                    try:
                        connection.request(method, path, body=payload)
                        reply = connection.getresponse()
                        return reply.status, reply.read()
                    finally:
                        connection.close()

                post = fetch("POST", "/reserve", b"ORDER-17")
                get = fetch("GET", "/quote")
                assert get == (200, b"ok") and calls["GET"] == 2, (get, calls)
                if guarded:
                    assert post == (503, b"try later") and writes == ["ORDER-17"], (post,writes,calls)
                else:
                    assert post == (200, b"ok") and writes == ["ORDER-17","ORDER-17"], (post,writes,calls)
                print(f"guarded={guarded}: POST={post[0]}, backend writes={len(writes)}; GET=200, reads=2")
            finally:
                if proxy.poll() is None:
                    proxy.terminate()
                    try:
                        proxy.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proxy.kill()
                        proxy.wait(timeout=3)


if __name__ == "__main__":
    haproxy = Path(sys.argv[1]).resolve(strict=True)
    subprocess.run([haproxy, "-v"], check=True, timeout=5)
    with TemporaryDirectory(prefix="haproxy-method-retry-") as tmp:
        scenario(haproxy, Path(tmp), False)
        scenario(haproxy, Path(tmp), True)
