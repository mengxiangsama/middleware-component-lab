import argparse
import json
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread


@contextmanager
def backend(name, received):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.path)
            payload = json.dumps({
                "service": name,
                "path": self.path,
                "forwarded_prefix": self.headers.get_all("X-Forwarded-Prefix", []),
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


def get(port, path):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def await_route(proxy, port, path):
    deadline = time.monotonic() + 15
    while proxy.poll() is None and time.monotonic() < deadline:
        try:
            status, body = get(port, path)
        except (ConnectionRefusedError, TimeoutError):
            pass
        else:
            if status != 404:
                return status, body
        time.sleep(0.05)
    raise RuntimeError("Traefik did not load the shipments route")


def expect(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def expect_route(path, result, service, upstream_path):
    status, body = result
    expect(status, 200, f"status for {path}")
    expect(json.loads(body), {
        "service": service,
        "path": upstream_path,
        "forwarded_prefix": ["/fulfillment"],
    }, f"backend response for {path}")
    print(f"200 {path} -> {service} {upstream_path}; X-Forwarded-Prefix=/fulfillment")


def verify(executable, directory, shipments_port, returns_port, shipment_hits, return_hits):
    template = Path(__file__).with_name("dynamic.toml").read_text(encoding="utf-8")
    config = directory / "dynamic.toml"
    config.write_text(
        template.replace("SHIPMENTS_PORT", str(shipments_port))
        .replace("RETURNS_PORT", str(returns_port)),
        encoding="utf-8",
    )
    port = free_port()
    log = directory / "traefik.log"
    with log.open("w", encoding="utf-8") as output:
        proxy = subprocess.Popen([
            str(executable),
            f"--entrypoints.web.address=127.0.0.1:{port}",
            f"--providers.file.filename={config}",
            "--providers.file.watch=false",
            "--global.checknewversion=false",
            "--global.sendanonymoususage=false",
        ], stdout=output, stderr=subprocess.STDOUT)
        try:
            shipment = "/fulfillment/shipments"
            expect_route(shipment, await_route(proxy, port, shipment), "shipments", "/shipments")
            shipment_detail = "/fulfillment/shipments/101?include=carrier"
            expect_route(shipment_detail, get(port, shipment_detail),
                         "shipments", "/shipments/101?include=carrier")
            return_detail = "/fulfillment/returns/202"
            expect_route(return_detail, get(port, return_detail), "returns", "/returns/202")

            for unknown in ("/fulfillment/shipments-archive", "/fulfillment/returns-v2", "/unknown"):
                expect(get(port, unknown)[0], 404, f"status for {unknown}")
                print(f"404 {unknown}")
            expect(shipment_hits, ["/shipments", "/shipments/101?include=carrier"], "shipment requests")
            expect(return_hits, ["/returns/202"], "return requests")
            print("upstream requests: shipments=2, returns=1")
        except Exception:
            print(log.read_text(encoding="utf-8"), file=sys.stderr)
            raise
        finally:
            proxy.terminate()
            try:
                proxy.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proxy.kill()
                proxy.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("traefik", type=Path, help="path to the native Traefik executable")
    args = parser.parse_args()
    executable = args.traefik.expanduser().resolve(strict=True)
    shipment_hits, return_hits = [], []
    with TemporaryDirectory(prefix="traefik-shipment-") as temporary:
        with backend("shipments", shipment_hits) as shipments_port:
            with backend("returns", return_hits) as returns_port:
                verify(executable, Path(temporary), shipments_port, returns_port,
                       shipment_hits, return_hits)


if __name__ == "__main__":
    main()
