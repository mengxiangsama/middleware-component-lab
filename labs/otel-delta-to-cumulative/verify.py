import argparse
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Thread


METRIC = "shipment.units"
WAREHOUSE = "wh-shanghai"
DELTA = 1
CUMULATIVE = 2
INTERVAL_NS = 10_000_000_000


@contextmanager
def receiver(messages):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/v1/metrics":
                self.send_error(404)
                return
            if self.headers.get_content_type() != "application/json":
                self.send_error(415)
                return
            content = self.rfile.read(int(self.headers["Content-Length"]))
            messages.put(json.loads(content))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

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


def attribute(key, value):
    return {"key": key, "value": {"stringValue": value}}


def delta_point(start, end, value):
    return {"resourceMetrics": [{
        "resource": {"attributes": [attribute("service.name", "shipment-worker")]},
        "scopeMetrics": [{
            "scope": {"name": "middleware-lab"},
            "metrics": [{
                "name": METRIC,
                "unit": "{shipment}",
                "sum": {
                    "aggregationTemporality": DELTA,
                    "isMonotonic": True,
                    "dataPoints": [{
                        "attributes": [attribute("warehouse", WAREHOUSE)],
                        "startTimeUnixNano": str(start),
                        "timeUnixNano": str(end),
                        "asInt": str(value),
                    }],
                },
            }],
        }],
    }]}


def post(port, payload):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("POST", "/v1/metrics", json.dumps(payload),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def await_collector(process, port):
    deadline = time.monotonic() + 12
    while process.poll() is None and time.monotonic() < deadline:
        try:
            status, body = post(port, {"resourceMetrics": []})
        except (ConnectionRefusedError, TimeoutError):
            pass
        else:
            if status == 200:
                return
            raise RuntimeError(f"Collector readiness returned HTTP {status}: {body!r}")
        time.sleep(0.05)
    raise RuntimeError("OTLP metrics endpoint did not become ready")


def expect(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def verify_points(process, port, messages):
    await_collector(process, port)
    expect(messages.empty(), True, "no export from an empty readiness request")
    start = time.time_ns() - 2 * INTERVAL_NS
    middle, end = start + INTERVAL_NS, start + 2 * INTERVAL_NS

    windows = [(start, middle, 2, 2), (middle, end, 3, 5)]
    for number, (window_start, window_end, increment, total) in enumerate(windows, start=1):
        status, body = post(port, delta_point(window_start, window_end, increment))
        expect(status, 200, f"OTLP input response {body!r}")
        try:
            exported = messages.get(timeout=5)
        except Empty as exc:
            raise RuntimeError(f"Missing export for input point {number}") from exc

        resource, = exported["resourceMetrics"]
        expect(resource["resource"]["attributes"],
               [attribute("service.name", "shipment-worker")], "resource")
        scope, = resource["scopeMetrics"]
        expect(scope["scope"]["name"], "middleware-lab", "instrumentation scope")
        metric, = scope["metrics"]
        expect(metric["name"], METRIC, "metric name")
        expect(metric["unit"], "{shipment}", "metric unit")
        series = metric["sum"]
        expect(series["aggregationTemporality"], CUMULATIVE, "temporality")
        expect(series["isMonotonic"], True, "monotonic sum")
        point, = series["dataPoints"]
        expect(point["attributes"], [attribute("warehouse", WAREHOUSE)], "warehouse")
        expect(int(point["startTimeUnixNano"]), start, "cumulative start")
        expect(int(point["timeUnixNano"]), window_end, "point timestamp")
        expect(int(point["asInt"]), total, "cumulative value")
        print(f"delta {increment} (T{number - 1}, T{number}] -> cumulative {total} "
              f"(T0, T{number}] warehouse={WAREHOUSE}")


def run(executable, directory, output_port, messages):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        input_port = reservation.getsockname()[1]

    env = dict(os.environ, LAB_OTLP_INPUT=f"127.0.0.1:{input_port}",
               LAB_OTLP_OUTPUT=f"http://127.0.0.1:{output_port}")
    config = Path(__file__).with_name("collector.yaml")
    log = directory / "collector.log"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen([str(executable), "--config", str(config)],
                                   stdout=output, stderr=subprocess.STDOUT, env=env)
        try:
            verify_points(process, input_port, messages)
        except Exception:
            print(log.read_text(encoding="utf-8"), file=sys.stderr)
            raise
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("collector", type=Path, help="path to the Collector Contrib executable")
    args = parser.parse_args()
    executable = args.collector.expanduser().resolve(strict=True)
    messages = Queue()
    with TemporaryDirectory(prefix="otel-delta-") as temporary, receiver(messages) as port:
        run(executable, Path(temporary), port, messages)


if __name__ == "__main__":
    main()
