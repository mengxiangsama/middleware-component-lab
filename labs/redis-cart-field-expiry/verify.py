from pathlib import Path
import json
import signal
import socket
import subprocess
import sys
import time

server, cli, root, version = sys.argv[1:]
with socket.socket() as endpoint:
    endpoint.bind(("127.0.0.1", 0))
    port = endpoint.getsockname()[1]


def stop(_signum, _frame):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, stop)
with (Path(root) / "redis.log").open("w+") as log:
    proc = subprocess.Popen(
        [server, "--bind", "127.0.0.1", "--port", str(port),
         "--save", "", "--appendonly", "no", "--dir", root, "--logfile", ""],
        stdout=log, stderr=subprocess.STDOUT,
    )
    def command(*args):
        reply = subprocess.check_output([cli, "-h", "127.0.0.1", "-p", str(port), "--json", *map(str, args)],
                                        timeout=3, text=True, stderr=subprocess.PIPE)
        return json.loads(reply)

    try:
        until = time.monotonic() + 5
        while proc.poll() is None and time.monotonic() < until:
            try:
                if command("PING") == "PONG":
                    break
            except subprocess.CalledProcessError:
                time.sleep(0.04)
        else:
            log.seek(0)
            raise AssertionError(log.read())
        # Ensure the process answering on this port is the one we own.
        info = subprocess.check_output([cli, "-h", "127.0.0.1", "-p", str(port),
                                        "--raw", "INFO", "SERVER"], timeout=3, text=True)
        assert f"process_id:{proc.pid}" in info.splitlines(), info
        assert f"redis_version:{version}" in info.splitlines(), info
        key = "test:cart:0007"
        fields = ("overwrite", "preserve", "increment")
        assert command("HSET", key, "regular", "permanent") == 1
        for field in fields:
            assert command("HSETEX", key, "FNX", "PX", 2600, "FIELDS", 1, field, 1) == 1
        before = command("HPEXPIRETIME", key, "FIELDS", 3, *fields)
        assert len(before) == 3 and all(t > 0 for t in before), before
        assert command("HSET", key, "overwrite", 2) == 0
        assert command("HSETEX", key, "FXX", "KEEPTTL", "FIELDS", 1, "preserve", 2) == 1
        assert command("HINCRBY", key, "increment", 1) == 2
        after = command("HPEXPIRETIME", key, "FIELDS", 3, *fields)
        assert after == [-1, *before[1:]], (before, after)
        assert command("HMGET", key, *fields, "regular") == ["2", "2", "2", "permanent"]
        until = time.monotonic() + 5
        while time.monotonic() < until:
            values = command("HMGET", key, *fields, "regular")
            if values == ["2", None, None, "permanent"]:
                break
            time.sleep(0.08)
        else:
            raise AssertionError(values)
        assert command("HSETEX", key, "FXX", "KEEPTTL", "FIELDS", 1, "preserve", 3) == 0
        assert command("HGET", key, "preserve") is None
        assert command("PTTL", key) == -1
        print(f"PASS Redis {version}: HSET loses deadline (-1); KEEPTTL and HINCRBY preserve exact timestamps; expired field FXX cannot recreate; regular item stays")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
