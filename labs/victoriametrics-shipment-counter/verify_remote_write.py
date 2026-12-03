#!/usr/bin/env python3
import argparse
import json
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import count
from pathlib import Path

from verify import METRIC, local_port, request, require

COLLECTOR = "prometheus-lab"
SELECTOR = f'{METRIC}{{job="shipment-worker",environment="production",collector="{COLLECTOR}"}}'
LABELS = {"__name__", "job", "environment", "warehouse", "instance", "collector"}


class ShipmentHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        value = next(self.server.counter)
        text = (f"# TYPE {METRIC} counter\n"
                f'{METRIC}{{environment="production",warehouse="{self.server.warehouse}"}} {value}\n')
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@contextmanager
def exporter(warehouse, initial, increment):
    with HTTPServer(("127.0.0.1", 0), ShipmentHandler) as server:
        server.warehouse = warehouse
        server.counter = count(initial, increment)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield f"127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def managed_process(name, args, directory):
    log_path = directory / f"{name}.log"
    with log_path.open("wb") as log:
        child = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
        try:
            yield name, child
        except Exception as error:
            raise RuntimeError(f"{error}\n{name} log:\n{log_path.read_text(errors='replace')}") from error
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def wait_for(description, probe, processes, timeout=20):
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        for name, child in processes:
            require(child.poll() is None, f"{name} exited with status {child.returncode}")
        try:
            result = probe()
            if result is not None:
                return result
        except (OSError, HTTPException, RuntimeError) as error:
            last_error = error
        time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for {description}. Last error: {last_error}")


def build_config(path, vm_port, targets):
    path.write_text(f"""global:
  scrape_interval: 1s
  scrape_timeout: 1s
  external_labels:
    collector: {COLLECTOR}
scrape_configs:
  - job_name: shipment-worker
    static_configs:
      - targets: {json.dumps(targets)}
remote_write:
  - url: http://127.0.0.1:{vm_port}/api/v1/write
    queue_config:
      batch_send_deadline: 500ms
""", encoding="utf-8")


def remote_samples(port, start, expected):
    body = request(port, "/api/v1/export", params={"match[]": SELECTOR, "start": start})
    series = {}
    for line in body.splitlines():
        row = json.loads(line)
        labels = row["metric"]
        require(set(labels) == LABELS and labels["__name__"] == METRIC
                and labels["job"] == "shipment-worker" and labels["environment"] == "production"
                and labels["collector"] == COLLECTOR, f"Unexpected remote labels: {labels}")
        key = (labels["warehouse"], labels["instance"])
        require(key in expected, f"Unexpected remote warehouse and instance: {key}")
        require(len(row["timestamps"]) == len(row["values"]), f"Unpaired samples for {key}: {row}")
        series.setdefault(key, []).extend(zip(row["timestamps"], row["values"]))
    if any(len(series.get(key, [])) < 2 for key in expected):
        return None

    observed = {}
    for key, raw in series.items():
        samples = sorted(raw)
        timestamps, values = zip(*samples)
        minimum, maximum = expected[key]
        require(all(a < b for a, b in zip(timestamps, timestamps[1:]))
                and all(a < b for a, b in zip(values, values[1:]))
                and all(minimum <= value < maximum for value in values),
                f"Expected strictly increasing samples from the fixture for {key}: {samples}")
        observed[key] = values
    return observed


def run(victoriametrics, prometheus):
    start = int(time.time())
    with tempfile.TemporaryDirectory(prefix="vm-shipment-remote-write-") as directory, ExitStack() as stack:
        root = Path(directory)
        east = stack.enter_context(exporter("east", 100, 2))
        west = stack.enter_context(exporter("west", 1000, 3))

        vm_port = local_port()
        vm = stack.enter_context(managed_process("VictoriaMetrics", [
            victoriametrics, f"-httpListenAddr=127.0.0.1:{vm_port}",
            f"-storageDataPath={root / 'vm-data'}", "-loggerLevel=WARN",
        ], root))
        wait_for("VictoriaMetrics /health", lambda: request(vm_port, "/health"), [vm])

        config = root / "prometheus.yml"
        build_config(config, vm_port, [east, west])
        prom_port = local_port()
        prom = stack.enter_context(managed_process("Prometheus", [
            prometheus, f"--web.listen-address=127.0.0.1:{prom_port}",
            f"--config.file={config}", f"--storage.tsdb.path={root / 'prom-data'}", "--log.level=warn",
        ], root))
        wait_for("Prometheus /-/ready", lambda: request(prom_port, "/-/ready"), [vm, prom])
        expected = {("east", east): (100, 1000), ("west", west): (1000, 2000)}
        observed = wait_for("at least two remote-written shipment samples per instance",
                            lambda: remote_samples(vm_port, start, expected), [vm, prom])
        for (warehouse, instance), samples in sorted(observed.items()):
            print(f"shipment_completed_total warehouse={warehouse} instance={instance} collector={COLLECTOR}: "
                  + ", ".join(str(value) for value in samples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify Prometheus scrapes and remote-writes shipment counters")
    parser.add_argument("--victoriametrics", default="victoria-metrics-prod")
    parser.add_argument("--prometheus", default="prometheus")
    arguments = parser.parse_args()
    run(arguments.victoriametrics, arguments.prometheus)
