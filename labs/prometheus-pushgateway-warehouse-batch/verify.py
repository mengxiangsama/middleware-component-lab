"""Verify service-level batch grouping and cleanup on a local Pushgateway."""

import argparse
from http.client import HTTPConnection
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


JOB = "shipment_reconciliation"
UNMATCHED = "shipment_reconcile_unmatched_shipments"
DURATION = "shipment_reconcile_duration_seconds"
SUCCESS = "shipment_reconcile_last_success_timestamp_seconds"
SAMPLE = re.compile(r"^(shipment_reconcile_\w+)\{([^}]*)\}\s+(\S+)$")
LABEL = re.compile(r'(\w+)="([^"]*)"')


def request(port, method, path, body=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    headers = {"Accept": "text/plain; version=0.0.4"}
    if body is not None:
        headers["Content-Type"] = "text/plain; version=0.0.4"
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()


def expect(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def scrape(port):
    status, body = request(port, "GET", "/metrics")
    expect(status, 200, "GET /metrics")
    samples = {}
    for line in body.splitlines():
        match = SAMPLE.fullmatch(line)
        if not match:
            continue
        metric, labels_text, value = match.groups()
        labels = dict(LABEL.findall(labels_text))
        key = (labels["job"], labels["warehouse"], metric)
        if key in samples:
            raise AssertionError(f"duplicate lab metric: {key}")
        samples[key] = float(value)
    return samples


def group_path(warehouse):
    return f"/metrics/job/{JOB}/warehouse/{warehouse}"


def push(port, warehouse, unmatched, duration=None, *, completed_at=None):
    metrics = f"# TYPE {UNMATCHED} gauge\n{UNMATCHED} {unmatched}\n"
    if completed_at is not None:
        metrics += f"# TYPE {SUCCESS} gauge\n{SUCCESS} {completed_at}\n"
    if duration is not None:
        metrics += f"# TYPE {DURATION} gauge\n{DURATION} {duration}\n"
    status, body = request(port, "PUT", group_path(warehouse), metrics)
    expect(status, 200, f"PUT for {warehouse}: {body}")


def awaited_scrape(port, expected):
    deadline = time.monotonic() + 5
    while True:
        samples = scrape(port)
        if samples == expected:
            return
        if time.monotonic() >= deadline:
            expect(samples, expected, "samples after group deletion")
        time.sleep(0.05)


def verify(port):
    expect(scrape(port), {}, "fresh gateway lab metrics")
    push(port, "shanghai", unmatched=3, duration=0.5)
    push(port, "beijing", unmatched=7, duration=0.75)
    beijing = {(JOB, "beijing", UNMATCHED): 7, (JOB, "beijing", DURATION): 0.75}

    expect(scrape(port), {
        **beijing,
        (JOB, "shanghai", UNMATCHED): 3,
        (JOB, "shanghai", DURATION): 0.5,
    }, "initial warehouse groups")
    print("Two groups: shanghai unmatched=3 duration=0.5; beijing unmatched=7 duration=0.75")

    push(port, "shanghai", unmatched=1)
    expect(scrape(port), {**beijing, (JOB, "shanghai", UNMATCHED): 1}, "Shanghai PUT replacement")
    print("Shanghai PUT: unmatched=1, old duration removed, Beijing unchanged")

    status, body = request(port, "DELETE", group_path("shanghai"))
    expect(status, 202, f"DELETE for shanghai: {body}")
    awaited_scrape(port, beijing)
    print("Shanghai DELETE: group removed, Beijing retained")


def await_gateway(process, port):
    deadline = time.monotonic() + 10
    while process.poll() is None and time.monotonic() < deadline:
        try:
            status, _ = request(port, "GET", "/-/ready")
            if status == 200:
                return
        except (ConnectionRefusedError, TimeoutError):
            pass
        time.sleep(0.05)
    raise RuntimeError("Pushgateway did not become ready")


def run(executable, directory):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]

    log = directory / "pushgateway.log"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen([str(executable), f"--web.listen-address=127.0.0.1:{port}"],
                                   stdout=output, stderr=subprocess.STDOUT, cwd=directory)
        try:
            await_gateway(process, port)
            verify(port)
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
    parser.add_argument("pushgateway", type=Path, help="path to the native Pushgateway executable")
    args = parser.parse_args()
    executable = args.pushgateway.expanduser().resolve(strict=True)
    with TemporaryDirectory(prefix="mcl-pushgateway-warehouse-") as temporary:
        run(executable, Path(temporary))


if __name__ == "__main__":
    main()
