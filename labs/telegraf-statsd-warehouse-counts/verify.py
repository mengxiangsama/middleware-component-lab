import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import time


CONFIG = Path(__file__).resolve().with_name("telegraf.toml")


def choose_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        return udp.getsockname()[1]


def wait_until(condition, process, logs):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(logs.read_text())
        if condition():
            return
        time.sleep(0.05)
    raise TimeoutError(logs.read_text())


def current_totals(metrics):
    if not metrics.exists():
        return {}

    counts = {}
    lines = metrics.read_text().splitlines(keepends=True)
    for line in lines:
        if not line.endswith("\n"):
            continue
        series, fields, _timestamp = line.split()
        measurement, *tags = series.split(",")
        if measurement != "shipment_count":
            continue
        warehouse = dict(tag.split("=", 1) for tag in tags)["warehouse"]
        value = dict(field.split("=", 1) for field in fields.split(","))["value"]
        counts[warehouse] = int(value.removesuffix("i").removesuffix("u"))
    return counts


def verify(telegraf, directory):
    port = choose_port()
    logs = directory / "telegraf.log"
    metrics = directory / "metrics.lp"
    environment = {
        **os.environ,
        "LAB_STATSD_PORT": str(port),
        "LAB_STATSD_METRICS": str(metrics),
    }

    with logs.open("w") as stream:
        process = subprocess.Popen(
            [telegraf, "--config", str(CONFIG)],
            cwd=directory,
            env=environment,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_until(
                lambda: f"127.0.0.1:{port}" in logs.read_text(),
                process,
                logs,
            )
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                target = ("127.0.0.1", port)
                udp.sendto(b"shipment_count:3|c|#warehouse:east\nshipment_count:1|c|#warehouse:west", target)
                wait_until(lambda: current_totals(metrics) == {"east": 3, "west": 1}, process, logs)
                print("first flush: east=3, west=1", flush=True)

                udp.sendto(b"shipment_count:2|c|#warehouse:east", target)
                wait_until(lambda: current_totals(metrics) == {"east": 5, "west": 1}, process, logs)
                print("second flush: east=5, west=1", flush=True)
                print("Influx line protocol output verified", flush=True)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--telegraf", default="telegraf")
    args = parser.parse_args()
    executable = shutil.which(args.telegraf)
    if executable is None:
        raise SystemExit("Install Telegraf or supply its binary path.")

    with TemporaryDirectory(prefix="telegraf-warehouse-statsd-") as temp:
        verify(str(Path(executable).resolve()), Path(temp))


if __name__ == "__main__":
    main()
