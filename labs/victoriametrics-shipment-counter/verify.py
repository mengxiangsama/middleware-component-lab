#!/usr/bin/env python3
import argparse
import json
import socket
import subprocess
import tempfile
import time
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlencode

METRIC = "shipment_completed_total"
ALL_ENVIRONMENTS = METRIC + '{job="shipment-worker"}'
PRODUCTION = METRIC + '{job="shipment-worker",environment="production"}'
START = 1767225600  # 2026-01-01 00:00:00 UTC
END = START + 180
FIXTURE = Path(__file__).with_name("shipments.prom")
EXPECTED_VALUES = {
    ("production", "east", "worker-a"): [100, 110, 3, 10],
    ("production", "west", "worker-b"): [1000, 1020, 1040, 1060],
    ("staging", "east", "worker-a"): [500, 550, 600, 650],
}


def require(condition, description):
    if not condition:
        raise RuntimeError(description)


def local_port():
    with closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def request(port, path, *, params=None, body=None, expected_status=200):
    if params:
        path += "?" + urlencode(params)
    method = "GET" if body is None else "POST"
    headers = {} if body is None else {"Content-Type": "text/plain"}
    with closing(HTTPConnection("127.0.0.1", port, timeout=2)) as connection:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        content = response.read().decode()
    require(response.status == expected_status, f"{method} {path}: HTTP {response.status} {content}")
    return content


def wait_ready(process, port):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        require(process.poll() is None, f"VictoriaMetrics exited with status {process.returncode}")
        try:
            request(port, "/health")
            return
        except (OSError, HTTPException):
            time.sleep(0.05)
    raise RuntimeError("VictoriaMetrics did not become ready")


def verify_raw_samples(port):
    exported = request(port, "/api/v1/export", params={
        "match[]": ALL_ENVIRONMENTS, "start": START, "end": END,
    })
    expected_timestamps = [timestamp * 1000 for timestamp in range(START, END + 1, 60)]
    series = {}
    for line in exported.splitlines():
        sample = json.loads(line)
        labels = sample["metric"]
        require(set(labels) == {"__name__", "job", "environment", "warehouse", "instance"}
                and labels["__name__"] == METRIC and labels["job"] == "shipment-worker",
                f"Unexpected labels: {labels}")
        key = (labels["environment"], labels["warehouse"], labels["instance"])
        require(key not in series and sample["timestamps"] == expected_timestamps,
                f"Unexpected timestamps or duplicate exported series: {sample}")
        series[key] = sample["values"]
    require(series == EXPECTED_VALUES, f"Unexpected raw series: {series}")


def check_query(port, expression, expected, group=None):
    result = json.loads(request(port, "/api/v1/query", params={
        "query": expression, "time": END,
    }))
    require(result["status"] == "success" and result["data"]["resultType"] == "vector",
            f"Unexpected query response: {result}")
    values = {}
    for row in result["data"]["result"]:
        timestamp, value = row["value"]
        labels = row["metric"]
        require(timestamp == END and set(labels) == ({group} if group else set()),
                f"Unexpected result labels or timestamp: {row}")
        key = labels[group] if group else "total"
        require(key not in values, f"Duplicate result: {row}")
        values[key] = float(value)
    require(values == expected, f"{expression} yielded {values}, expected {expected}")
    return values


def verify(port):
    request(port, "/api/v1/import/prometheus", body=FIXTURE.read_bytes(), expected_status=204)
    request(port, "/internal/force_flush")
    verify_raw_samples(port)
    check_query(port, f"sum by (instance) (resets({PRODUCTION}[3m]))",
                {"worker-a": 1, "worker-b": 0}, group="instance")
    check_query(port, f"sum(increase({PRODUCTION}[3m]))", {"total": 80})
    check_query(port, f"sum by (warehouse) (increase({PRODUCTION}[3m]))",
                {"east": 20, "west": 60}, group="warehouse")
    check_query(port, f"sum({PRODUCTION}) - sum({PRODUCTION} offset 3m)", {"total": -30})
    check_query(port, f"increase(sum({PRODUCTION})[3m:1m])", {"total": 57})
    check_query(port, f"sum(increase({ALL_ENVIRONMENTS}[3m]))", {"total": 230})
    print("Imported 12 samples across 3 distinct time series")
    print("Production resets: worker-a=1, worker-b=0")
    print("Production shipments: total=80, east=20, west=60")
    print("Naive end-minus-start=-30, aggregate first=57, including staging=230")


def run(binary):
    port = local_port()
    with tempfile.TemporaryDirectory(prefix="vm-shipment-counter-") as directory:
        root = Path(directory)
        log_path = root / "victoriametrics.log"
        with log_path.open("wb") as log:
            process = subprocess.Popen([
                binary, f"-httpListenAddr=127.0.0.1:{port}", f"-storageDataPath={root / 'data'}",
                "-retentionPeriod=1200", "-search.disableCache", "-loggerLevel=WARN",
            ], stdout=log, stderr=subprocess.STDOUT)
            try:
                wait_ready(process, port)
                verify(port)
            except Exception as error:
                raise RuntimeError(f"{error}\nVictoriaMetrics log:\n{log_path.read_text()}") from error
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify VictoriaMetrics counter reset handling")
    parser.add_argument("--victoriametrics", default="victoria-metrics-prod",
                        help="Path to the single-node VictoriaMetrics executable")
    run(parser.parse_args().victoriametrics)
