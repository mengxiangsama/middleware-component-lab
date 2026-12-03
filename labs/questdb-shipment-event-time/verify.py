import argparse
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode


EVENTS = [
    ("shipment-103", 20, "2026-01-08T10:01:20Z"),
    ("shipment-102", 7, "2026-01-08T10:00:40Z"),
    ("shipment-104", 18, "2026-01-08T10:01:55Z"),
    ("shipment-101", 11, "2026-01-08T10:00:05Z"),
]


def request(port, method, path, body=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        headers = {"Content-Type": "text/plain"} if body is not None else {}
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def sql(port, query):
    status, body = request(port, "GET", "/exec?" + urlencode({"query": query}))
    if status != 200:
        raise RuntimeError(f"SQL HTTP {status}: {body.decode()}")
    return json.loads(body)


def expect(actual, expected, description):
    if actual != expected:
        raise AssertionError(f"{description}: expected {expected!r}, got {actual!r}")


def wait_until(description, ready, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.05)
    raise RuntimeError(f"Timed out waiting for {description}")


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def verify(port, process):
    def ready():
        if process.poll() is not None:
            raise RuntimeError(f"QuestDB exited with status {process.returncode}")
        try:
            return sql(port, "SELECT 1")["dataset"] == [[1]]
        except (ConnectionRefusedError, TimeoutError):
            return False

    wait_until("QuestDB HTTP SQL readiness", ready)
    sql(port, """
        CREATE TABLE shipment_events (
            shipment_id SYMBOL,
            units LONG,
            event_time TIMESTAMP
        ) TIMESTAMP(event_time) PARTITION BY DAY WAL
        """)
    metadata = sql(port, """
        SELECT designatedTimestamp, partitionBy, walEnabled
        FROM tables() WHERE table_name = 'shipment_events'
        """)["dataset"]
    expect(metadata, [["event_time", "DAY", True]], "table metadata")
    print("table designated timestamp=event_time, partition=DAY, WAL=true")

    for count, (shipment_id, units, event_time) in enumerate(EVENTS, start=1):
        nanos = int(timestamp(event_time).timestamp()) * 1_000_000_000
        line = f"shipment_events,shipment_id={shipment_id} units={units}i {nanos}\n"
        status, body = request(port, "POST", "/write?precision=ns", line.encode())
        expect(status, 204, f"ILP response for {shipment_id}: {body.decode()}")
        wait_until(f"row {count} to become SQL-visible", lambda: sql(
            port, "SELECT count() FROM shipment_events"
        )["dataset"] == [[count]])
        print(f"HTTP ILP committed and SQL-visible: {shipment_id} {event_time} units={units}")

    rows = sql(port, """
        SELECT shipment_id, units, event_time
        FROM shipment_events ORDER BY event_time
        """)["dataset"]
    actual = [(shipment_id, units, timestamp(event_time))
              for shipment_id, units, event_time in rows]
    expected = sorted([(shipment_id, units, timestamp(event_time))
                       for shipment_id, units, event_time in EVENTS], key=lambda row: row[2])
    expect(actual, expected, "event-time order and shipment values")
    print("SQL event-time order:", ", ".join(row[0] for row in rows))

    buckets = sql(port, """
        SELECT event_time, sum(units) AS shipment_units
        FROM shipment_events SAMPLE BY 1m ALIGN TO CALENDAR ORDER BY event_time
        """)["dataset"]
    expect([(timestamp(start), units) for start, units in buckets], [
        (timestamp("2026-01-08T10:00:00Z"), 18),
        (timestamp("2026-01-08T10:01:00Z"), 38),
    ], "UTC minute buckets")
    for start, units in buckets:
        print(f"UTC minute {timestamp(start).isoformat()} units={units}")


def run(jar, directory):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]

    conf = directory / "conf"
    conf.mkdir()
    (conf / "server.conf").write_text(
        f"http.bind.to=127.0.0.1:{port}\n"
        "http.min.enabled=false\n"
        "pg.enabled=false\n"
        "line.tcp.enabled=false\n"
        "line.udp.enabled=false\n"
        "qwp.udp.enabled=false\n"
        "shared.worker.count=2\n"
        "telemetry.enabled=false\n",
        encoding="utf-8",
    )
    tmp = directory / "jvm-tmp"
    tmp.mkdir()
    java_home = os.environ.get("JAVA_HOME")
    java = str(Path(java_home) / "bin" / "java") if java_home else "java"
    env = {key: value for key, value in os.environ.items() if not key.startswith("QDB_")}
    log = directory / "questdb.log"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen([
            java, "-Xms64m", "-Xmx256m", f"-Djava.io.tmpdir={tmp}",
            "--sun-misc-unsafe-memory-access=allow",
            "--enable-native-access=io.questdb",
            "--add-opens=java.base/java.lang=io.questdb",
            "--add-opens=java.base/java.lang.reflect=io.questdb",
            "--add-opens=java.base/java.nio=io.questdb",
            "--add-opens=java.base/java.time.zone=io.questdb",
            "--add-exports=java.base/jdk.internal.vm=io.questdb",
            "-p", str(jar), "-m", "io.questdb/io.questdb.ServerMain", "-d", str(directory),
        ], stdout=output, stderr=subprocess.STDOUT, env=env)
        try:
            verify(port, process)
        except Exception:
            print(log.read_text(encoding="utf-8"), file=sys.stderr)
            raise
        finally:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("questdb_jar", type=Path, help="core JAR from the official QuestDB distribution")
    args = parser.parse_args()
    jar = args.questdb_jar.expanduser().resolve(strict=True)
    with TemporaryDirectory(prefix="questdb-shipment-") as temporary:
        run(jar, Path(temporary))


if __name__ == "__main__":
    main()
