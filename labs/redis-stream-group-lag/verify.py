"""Check Redis Streams consumer-group counters against a newly launched, loopback-only Redis."""
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

server, cli, folder, expected_version = sys.argv[1:]
def equal(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}; got {actual!r}")


def handle_term(_signal, _frame):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, handle_term)

with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]


def redis(*args, mode="--json"):
    return subprocess.check_output(
        [cli, "-2", "-e", "-h", "127.0.0.1", "-p", str(port), mode, *args],
        encoding="utf-8", timeout=3, stderr=subprocess.PIPE,
    )


def cmd(*args):
    return json.loads(redis(*args))


with (Path(folder) / "server.log").open("w+") as log:
    proc = subprocess.Popen(
        [server, "--bind", "127.0.0.1", "--port", str(port), "--protected-mode", "yes",
         "--save", "", "--appendonly", "no", "--dir", folder, "--daemonize", "no"],
        stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 8
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                lines = redis("INFO", "server", mode="--raw").splitlines()
                if f"process_id:{proc.pid}" in lines:
                    equal([line for line in lines if line.startswith("redis_version:")],
                          [f"redis_version:{expected_version}"])
                    break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                pass
            time.sleep(0.05)
        else:
            log.seek(0)
            raise RuntimeError(f"test Redis did not start or did not match PID:\n{log.read()}")

        key = "orders:alerts"
        for event, order in [("1000-0", "order-101"), ("2000-0", "order-102"), ("3000-0", "order-103")]:
            equal(cmd("XADD", key, event, "order_id", order), event)

        def state(group):
            for raw in cmd("XINFO", "GROUPS", key):
                group_info = dict(zip(raw[::2], raw[1::2], strict=True))
                if group_info["name"] == group:
                    equal(cmd("XPENDING", key, group)[0], group_info["pending"])
                    return group_info["lag"], group_info["pending"]
            raise AssertionError(f"missing group {group}")

        def read(group, count=10):
            rows = cmd("XREADGROUP", "GROUP", group, "worker", "COUNT", str(count), "STREAMS", key, ">")
            if rows is None:
                return []
            equal(rows[0][0], key)
            return [r[0] for r in rows[0][1]]

        equal(cmd("XGROUP", "CREATE", key, "from-start", "0-0"), "OK")
        equal(cmd("XGROUP", "CREATE", key, "new-only", "$"), "OK")
        equal(cmd("XGROUP", "CREATE", key, "manual", "1500-0"), "OK")
        equal(state("from-start"), (3, 0))
        equal(state("new-only"), (0, 0))
        equal(state("manual"), (None, 0))
        equal(read("new-only"), [])

        equal(read("from-start", 2), ["1000-0", "2000-0"])
        equal(state("from-start"), (1, 2))
        equal(cmd("XACK", key, "from-start", "1000-0", "2000-0"), 2)
        equal(state("from-start"), (1, 0))
        equal(read("from-start"), ["3000-0"])
        equal(state("from-start"), (0, 1))
        equal(cmd("XACK", key, "from-start", "3000-0"), 1)
        equal(state("from-start"), (0, 0))

        equal(read("manual"), ["2000-0", "3000-0"])
        equal(state("manual"), (0, 2))
        equal(cmd("XADD", key, "4000-0", "order_id", "order-104"), "4000-0")
        equal(state("new-only"), (None, 0)) # 7.4.2: before this group delivers its first new record
        equal(read("new-only"), ["4000-0"])
        equal(state("new-only"), (0, 1))
        print(f"PASS Redis {expected_version}: startup lag=3 pending=0; "
              "delivery and ACK change different counters; $ skipped history; new-only and manual lag can be null")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
