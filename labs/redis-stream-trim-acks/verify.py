"""Exercise XTRIM policies against a newly launched, loopback-only Redis."""
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

server, cli, folder, expected_version = sys.argv[1:]
first, second, third = "1000-0", "2000-0", "3000-0"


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


def entries(key, group, cursor):
    reply = cmd("XREADGROUP", "GROUP", group, "worker", "STREAMS", key, cursor)
    if not reply:
        return []
    equal(reply[0][0], key)
    return reply[0][1]


def pending(key, group):
    return [r[0] for r in cmd("XPENDING", key, group, "-", "+", "10")]


def bodies(key):
    return [r[0] for r in cmd("XRANGE", key, "-", "+")]


def prepare(key):
    for event, order in [(first, "order-101"), (second, "order-102"), (third, "order-103")]:
        equal(cmd("XADD", key, event, "order_id", order), event)
    for group in ("inventory", "notify"):
        equal(cmd("XGROUP", "CREATE", key, group, "0"), "OK")
        equal([r[0] for r in entries(key, group, ">")], [first, second, third])
        equal(cmd("XACK", key, group, first), 1)
    equal(cmd("XACK", key, "inventory", second), 1)
    equal(pending(key, "inventory"), [third])
    equal(pending(key, "notify"), [second, third])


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

        for policy in ("ACKED", "KEEPREF", "DELREF"):
            key = "orders:" + policy.lower()
            prepare(key)
            deleted = cmd("XTRIM", key, "MAXLEN", "=", "1", policy)
            if policy == "ACKED":
                equal(deleted, 1)
                equal(bodies(key), [second, third])
                equal(pending(key, "inventory"), [third])
                equal(pending(key, "notify"), [second, third])
                equal(entries(key, "notify", "0")[0], [second, ["order_id", "order-102"]])
                equal(cmd("XACK", key, "notify", second), 1)
                equal(cmd("XTRIM", key, "MAXLEN", "=", "1", policy), 1)
                equal(bodies(key), [third])
            else:
                equal(deleted, 2)
                equal(bodies(key), [third])
                equal(pending(key, "inventory"), [third])
                equal(pending(key, "notify"), [second, third] if policy == "KEEPREF" else [third])
                reply = entries(key, "notify", "0")
                if policy == "KEEPREF":
                    equal(reply[0], [second, None])
                else:
                    equal([r[0] for r in reply], [third])
            print(f"{policy}: deleted_in_first_trim={deleted}; notify history verified")
        print(f"PASS Redis {expected_version}: two consumer groups, three exact trim policies")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
