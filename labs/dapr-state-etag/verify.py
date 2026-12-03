import argparse
import json
import os
import socket
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


LAB_DIRECTORY = Path(__file__).resolve().parent
STATE_PATH = "/v1.0/state/stock"
ITEM_KEY = "east-sku-101"
LOOPBACK_HTTP = build_opener(ProxyHandler({}))


def choose_ports():
    with ExitStack() as resources:
        ports = []
        for _ in range(3):
            listener = resources.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            ports.append(listener.getsockname()[1])
        return ports


def request(base_url, path, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    http_request = Request(base_url + path, data=body, headers={"Content-Type": "application/json"})
    try:
        with LOOPBACK_HTTP.open(http_request, timeout=3) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        with error:
            return error.code, error.headers, error.read()


def wait_for_state_api(process, base_url):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline and process.poll() is None:
        try:
            if request(base_url, "/v1.0/healthz/outbound")[0] == 204:
                return
        except URLError:
            pass
        time.sleep(0.05)
    raise RuntimeError("Dapr outbound API failed to become ready")


def read_stock(base_url):
    status, headers, body = request(base_url, f"{STATE_PATH}/{ITEM_KEY}")
    assert status == 200, (status, body)
    return json.loads(body)["available"], headers["ETag"]


def replace_stock(base_url, available, etag=None):
    state = {"key": ITEM_KEY, "value": {"available": available}}
    if etag is not None:
        state.update({"etag": etag, "options": {"concurrency": "first-write"}})
    return request(base_url, STATE_PATH, [state])


def verify_two_writers(base_url):
    status, _, body = replace_stock(base_url, 10)
    assert status == 204, (status, body)
    available_a, etag_a = read_stock(base_url)
    available_b, etag_b = read_stock(base_url)
    assert available_a == available_b == 10 and etag_a and etag_a == etag_b

    status, _, body = replace_stock(base_url, available_a - 3, etag_a)
    assert status == 204, (status, body)
    available, current_etag = read_stock(base_url)
    assert available == 7 and current_etag and current_etag != etag_a

    status, _, body = replace_stock(base_url, available_b - 2, etag_b)
    assert status == 409, (status, body)
    assert read_stock(base_url) == (7, current_etag)

    status, _, body = replace_stock(base_url, available - 2, current_etag)
    assert status == 204, (status, body)
    final, final_etag = read_stock(base_url)
    assert final == 5 and final_etag != current_etag
    print(f"Initial: 10 / ETag {etag_a}; A: 204, 7 / ETag {current_etag}")
    print(f"B stale: 409, still 7 / ETag {current_etag}; B after reread: 204, 5 / ETag {final_etag}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    daprd = parser.parse_args().binary.resolve()
    http, grpc, internal = choose_ports()
    command = [
        str(daprd), "--app-id", "warehouse-stock",
        "--resources-path", str(LAB_DIRECTORY / "components"),
        "--dapr-listen-addresses", "127.0.0.1",
        "--dapr-internal-grpc-listen-address", "127.0.0.1",
        "--dapr-http-port", str(http), "--dapr-grpc-port", str(grpc),
        "--dapr-internal-grpc-port", str(internal), "--enable-metrics=false",
    ]
    base_url = f"http://127.0.0.1:{http}"
    with TemporaryDirectory(prefix="dapr-stock-") as directory:
        with (Path(directory) / "daprd.log").open("w+") as log:
            environment = {**os.environ, "DAPR_HOST_IP": "127.0.0.1"}
            with subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=environment) as process:
                try:
                    wait_for_state_api(process, base_url)
                    verify_two_writers(base_url)
                except Exception:
                    log.seek(0)
                    print(log.read())
                    raise
                finally:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=6)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()


if __name__ == "__main__":
    main()
