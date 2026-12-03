"""Exercise a real HAProxy per-merchant rate limit on loopback."""

import argparse
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from secrets import token_hex
from shutil import which
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep


LAB = Path(__file__).resolve().parent
LOOPBACK = "127.0.0.1"


class QuoteHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/quotes/shipment":
            self.send_error(404)
            return
        body = json.dumps({
            "quote_cents": 4200,
            "request_id": self.headers.get("X-Lab-Request-Id"),
            "authorization_present": "Authorization" in self.headers,
            "merchant_header_present": "X-Internal-Merchant" in self.headers,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def expect(actual, expected, step):
    if actual != expected:
        raise AssertionError(f"{step}: expected {expected!r}, got {actual!r}")


def available_port():
    with socket.socket() as listener:
        listener.bind((LOOPBACK, 0))
        return listener.getsockname()[1]


def request(port, request_id, *, token=None, external_merchant=None):
    headers = {"X-Lab-Request-Id": request_id}
    if token:
        headers["Authorization"] = "Bearer " + token
    if external_merchant:
        headers["X-Internal-Merchant"] = external_merchant
    with closing(HTTPConnection(LOOPBACK, port, timeout=3)) as connection:
        connection.request("GET", "/quotes/shipment", headers=headers)
        response = connection.getresponse()
        return response.status, response.read()


def wait_ready(proxy, port, log):
    deadline = monotonic() + 8
    while monotonic() < deadline and proxy.poll() is None:
        try:
            status, _ = request(port, "readiness", external_merchant="merchant-b")
            expect(status, 401, "Unauthenticated request with claimed merchant ID")
            return
        except (OSError, HTTPException):
            sleep(0.1)
    raise RuntimeError(f"HAProxy did not become ready.\n{log.read_text()}")


def check_quote(port, request_id, token, external_merchant=None):
    status, body = request(port, request_id, token=token, external_merchant=external_merchant)
    expect(status, 200, request_id)
    expect(json.loads(body), {
        "quote_cents": 4200,
        "request_id": request_id,
        "authorization_present": False,
        "merchant_header_present": False,
    }, "Actual quote server response")


def verify(port, first_token, second_token):
    for index in range(1, 4):
        check_quote(port, f"merchant-a-{index}", first_token)
    status, _ = request(port, "merchant-a-fourth", token=first_token)
    expect(status, 429, "A's fourth request")
    status, _ = request(port, "merchant-a-forges-b", token=first_token, external_merchant="merchant-b")
    expect(status, 429, "A claiming B's merchant ID")
    print("A: 200, 200, 200, 429; a caller-supplied merchant-b header still received 429")

    check_quote(port, "merchant-b-forges-a", second_token, external_merchant="merchant-a")
    print("B: 200 on the same source IP; the quote server saw neither internal header nor credential")

    # Let two four-second rate periods pass without another request for A.
    sleep(8.25)
    check_quote(port, "merchant-a-after-quiet", first_token)
    print("A after two quiet rate periods: 200")


def stop(proxy):
    if proxy.poll() is not None:
        return
    proxy.terminate()
    try:
        proxy.wait(timeout=4)
    except subprocess.TimeoutExpired:
        proxy.kill()
        proxy.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="haproxy", help="HAProxy executable")
    args = parser.parse_args()
    binary = which(args.binary)
    if not binary:
        parser.error("HAProxy executable was not found")
    print(subprocess.check_output([binary, "-v"], text=True, timeout=5).splitlines()[0])
    first_token, second_token = token_hex(16), token_hex(16)

    with TemporaryDirectory(prefix="haproxy-merchant-rate-") as path, \
            ThreadingHTTPServer((LOOPBACK, 0), QuoteHandler) as backend:
        front_port = available_port()
        environment = {**os.environ, "LAB_FRONT_PORT": str(front_port),
                       "LAB_BACK_PORT": str(backend.server_port),
                       "LAB_TOKEN_A": first_token, "LAB_TOKEN_B": second_token}
        config = str(LAB / "haproxy.cfg")
        subprocess.run([binary, "-c", "-q", "-f", config], check=True, env=environment, timeout=8)

        thread = Thread(target=backend.serve_forever, daemon=True)
        thread.start()
        try:
            log = Path(path) / "haproxy.log"
            with log.open("w", encoding="utf-8") as stream:
                proxy = subprocess.Popen([binary, "-db", "-f", config], env=environment,
                                         stdout=stream, stderr=subprocess.STDOUT)
            try:
                wait_ready(proxy, front_port, log)
                print("Missing credentials plus a caller-supplied merchant header: 401")
                verify(front_port, first_token, second_token)
            finally:
                stop(proxy)
        finally:
            backend.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
