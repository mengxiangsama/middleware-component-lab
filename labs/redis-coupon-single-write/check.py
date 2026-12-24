"""Local Redis only. No production clients or data."""
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

server, redis_cli = (str(Path(arg).resolve()) for arg in sys.argv[1:])
script = Path(__file__).with_name("reserve.lua")


def exercise(call):
    command = call

    assert command("SET", "legacy:quota", "5") == "OK"
    assert command("SET", "legacy:receipts", "old-format") == "OK"
    old = """redis.call('DECRBY', KEYS[1], 2)
             redis.call('HSET', KEYS[2], ARGV[1], 2)
             return 'RESERVED'"""
    for expected in ("3", "1"):
        assert "WRONGTYPE" in command("EVAL", old, "2", "legacy:quota", "legacy:receipts", "R1")
        assert command("GET", "legacy:quota") == expected
        assert command("GET", "legacy:receipts") == "old-format"
    print("legacy: two WRONGTYPE errors, quota 5 -> 3 -> 1; no receipt")

    def reserve(key, request, qty):
        return call("--eval", str(script), key, ",", request, qty)

    assert command("SET", "bad-format", "old-format") == "OK"
    assert reserve("bad-format", "R1", "2") == "UNAVAILABLE"
    assert command("GET", "bad-format") == "old-format"
    assert reserve("missing", "R1", "2") == "UNAVAILABLE"
    assert command("EXISTS", "missing") == "0"
    assert command("HSET", "bad-quota", "remaining", "7x") == "1"
    assert reserve("bad-quota", "R1", "2") == "UNAVAILABLE"
    assert command("HLEN", "bad-quota") == "1"
    assert command("HGET", "bad-quota", "remaining") == "7x"
    assert command("HSET", "coupon:g9", "remaining", "5") == "1"
    assert reserve("coupon:g9", "R1", "02") == "INVALID_REQUEST"
    assert reserve("coupon:g9", "R1", "2") == "RESERVED"
    assert reserve("coupon:g9", "R1", "2") == "RESERVED"
    assert reserve("coupon:g9", "R1", "1") == "CONFLICT"
    assert reserve("coupon:g9", "R2", "4") == "SOLD_OUT"
    assert command("HMGET", "coupon:g9", "remaining", "request:R1") == "3\n2"
    assert command("HLEN", "coupon:g9") == "2"
    print("single HSET: quota 5 -> 3, one receipt R1=2; retry same, conflict and sold-out don't write")


with TemporaryDirectory(prefix="redis-coupon-") as root:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])

    def call(*args):
        run = subprocess.run([redis_cli, "-h", "127.0.0.1", "-p", port, "--raw", *args],
                             capture_output=True, text=True, timeout=3)
        if run.returncode:
            raise RuntimeError(run.stderr or run.stdout)
        return run.stdout.strip()

    with (Path(root) / "redis.log").open("w+") as log:
        proc = subprocess.Popen([server, "--bind", "127.0.0.1", "--port", port,
                                 "--dir", root, "--save", "", "--appendonly", "no"],
                                stdout=log, stderr=log)
        try:
            for _ in range(50):
                if proc.poll() is not None:
                    log.seek(0)
                    raise RuntimeError(log.read())
                try:
                    ready = call("PING") == "PONG"
                except RuntimeError:
                    ready = False
                if ready:
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("test server did not become ready")
            exercise(call)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
