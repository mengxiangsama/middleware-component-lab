import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
import threading
import time

BODY = b'{"sku":"SKU-100","title":"Public catalog item"}'
CLIENTS = 8
TEMPLATE = Path(__file__).with_name("nginx.conf.template").read_text()


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(p, path, barrier=None):
    client = HTTPConnection("127.0.0.1", p, timeout=8)
    try:
        client.request("GET", path)
        if barrier:
            barrier.wait(timeout=4)
        response = client.getresponse()
        return response.status, response.getheader("X-Lab-Cache"), response.read()
    finally:
        client.close()


def render(template, proxy, origin, locking, age, timeout):
    cfg = template.replace("__PROXY__", str(proxy)).replace("__ORIGIN__", str(origin))
    return cfg.replace("__LOCK__", locking).replace("__AGE__", age).replace("__TIMEOUT__", timeout)


@contextmanager
def nginx(binary, root, proxy, origin, locking, *, age="5s", timeout="5s", template=TEMPLATE):
    cfg = render(template, proxy, origin, locking, age, timeout)
    (root / "nginx.conf").write_text(cfg)
    (root / "html").mkdir()
    (root / "html" / "ready").write_bytes(b"cache-lock-lab")
    args = [binary, "-p", str(root) + "/", "-e", "stderr", "-c", "nginx.conf"]
    checked = subprocess.run(args + ["-t"], timeout=5, capture_output=True, text=True)
    require(checked.returncode == 0, checked.stderr)
    with (root / "nginx.log").open("w+") as log:
        process = subprocess.Popen(args, stdout=log, stderr=log)
        try:
            for _ in range(80):
                if process.poll() is not None:
                    log.seek(0)
                    raise AssertionError(log.read())
                try:
                    if request(proxy, "/ready") == (200, None, b"cache-lock-lab"):
                        break
                except ConnectionRefusedError:
                    time.sleep(.05)
            else:
                raise AssertionError("NGINX did not start")
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


def exercise(binary, locking, expected):
    hits = 0
    gate = threading.Condition()
    release = threading.Event()

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal hits
            with gate:
                hits += 1
                gate.notify_all()
            if not release.wait(timeout=6):
                self.send_error(504)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY)

        def log_message(self, *_):
            pass

    class Server(ThreadingHTTPServer):
        request_queue_size = CLIENTS + 2

    with tempfile.TemporaryDirectory(prefix="nginx-cache-lock-") as work:
        with Server(("127.0.0.1", 0), Origin) as origin:
            thread = threading.Thread(target=origin.serve_forever)
            thread.start()
            try:
                proxy = port()
                with nginx(binary, Path(work), proxy, origin.server_port, locking):
                    barrier = threading.Barrier(CLIENTS + 1)
                    with ThreadPoolExecutor(CLIENTS) as executor:
                        tasks = [executor.submit(request, proxy, "/public/catalog/SKU-100", barrier)
                                 for _ in range(CLIENTS)]
                        try:
                            barrier.wait(timeout=4)
                            with gate:
                                require(gate.wait_for(lambda: hits >= expected, timeout=4),
                                        f"did not see {expected} origin hits; saw {hits}")
                        finally:
                            release.set()
                        responses = [task.result(timeout=8) for task in tasks]
                    require(all(status == 200 and body == BODY for status, _, body in responses),
                            responses)
                    statuses = [status for _, status, _ in responses]
                    require(hits == expected and statuses.count("MISS") == expected, (hits, statuses))
                    require(statuses.count("HIT") == CLIENTS - expected, statuses)
                    warm = request(proxy, "/public/catalog/SKU-100")
                    require(warm == (200, "HIT", BODY) and hits == expected, (warm, hits))
                    print(f"lock={locking}: origin={hits}, MISS={expected}, HIT={CLIENTS - expected}, warm=HIT")
            finally:
                release.set()
                origin.shutdown()
                thread.join(timeout=3)
                require(not thread.is_alive(), "origin did not stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default="nginx")
    binary = shutil.which(parser.parse_args().nginx)
    if not binary:
        parser.error("NGINX executable not found")
    subprocess.run([binary, "-v"], check=True, timeout=3)
    exercise(binary, "off", CLIENTS)
    exercise(binary, "on", 1)
