"""Local Redis only. No production clients or data."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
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

    def reserve(key, request, qty, owner="001"):
        return call("--eval", str(script), key, ",", request, qty, owner)

    assert command("SET", "bad-format", "old-format") == "OK"
    assert reserve("bad-format", "R1", "2") == "UNAVAILABLE"
    assert command("GET", "bad-format") == "old-format"
    assert reserve("missing", "R1", "2") == "UNAVAILABLE"
    assert command("EXISTS", "missing") == "0"
    assert command("HSET", "bad-quota", "remaining_v2", "7x") == "1"
    assert reserve("bad-quota", "R1", "2") == "UNAVAILABLE"
    assert command("HLEN", "bad-quota") == "1"
    assert command("HGET", "bad-quota", "remaining_v2") == "7x"
    assert command("HSET", "coupon:g9", "remaining_v2", "5") == "1"
    assert reserve("coupon:g9", "R1", "02") == "INVALID_REQUEST"
    assert reserve("coupon:g9", "R1", "2") == "RESERVED"
    assert reserve("coupon:g9", "R1", "2") == "RESERVED"
    assert reserve("coupon:g9", "R1", "1") == "CONFLICT"
    assert reserve("coupon:g9", "R2", "4") == "SOLD_OUT"
    assert command("HMGET", "coupon:g9", "remaining_v2", "request:R1") == "3\n001:2"
    assert command("HLEN", "coupon:g9") == "2"
    print("single HSET: quota 5 -> 3, one receipt R1=001:2; retry same, conflict and sold-out don't write")

    assert command("HSET", "legacy", "remaining", "3", "request:R", "2") == "2"
    assert reserve("legacy", "R", "2") == "UNAVAILABLE"
    assert command("HSET", "legacy", "remaining_v2", "3") == "1"
    assert reserve("legacy", "R", "2") == "UNAVAILABLE"
    assert command("HSET", "broken", "remaining_v2", "3", "request:R", "2") == "2"
    assert reserve("broken", "R", "2") == "UNAVAILABLE"
    assert command("HGET", "broken", "remaining_v2") == "3"
    assert call("--eval", str(script), "coupon:g9", ",", "R1", "2") == "INVALID_REQUEST"
    for bad in ("", "a:b", "x" * 65):
        assert reserve("coupon:g9", "R1", "2", bad) == "INVALID_REQUEST"

    def race(key, ids, failure):
        assert command("HSET", key, "remaining_v2", "1") == "1"
        gate = Barrier(2, timeout=3)

        def attempt(pair):
            request, account = pair
            gate.wait()
            return reserve(key, request, "1", account)

        with ThreadPoolExecutor(2) as clients:
            results = list(clients.map(attempt, ids))
        assert sorted(results) == sorted(["RESERVED", failure]), results
        request, owner = ids[results.index("RESERVED")]
        assert reserve(key, request, "1", owner) == "RESERVED"
        assert reserve(key, request, "2", owner) == "CONFLICT"
        assert reserve(key, "late", "1", owner) == "SOLD_OUT"
        assert command("HLEN", key) == "2"
        assert command("HMGET", key, "remaining_v2", "request:" + request) == "0\n" + owner + ":1"

    race("same", [("R", "001"), ("R", "1")], "CONFLICT")
    race("different", [("A", "001"), ("B", "1")], "SOLD_OUT")
    race("retry", [("R", "001"), ("R", "001")], "RESERVED")
    print("same ID: conflict; distinct IDs: sold out; identical retries: both reserved")
    print("each race: remaining=0, one owner receipt; old and malformed formats blocked")

    def freeze(key):
        return call("--eval", str(script.with_name("freeze.lua")), key)

    for key in ("bad-format", "legacy", "bad-quota", "missing"):
        assert freeze(key) == "UNAVAILABLE"
    for bad in ("frozen:01", "frozen:", "frozen:1000001"):
        command("HSET", "invalid", "remaining_v2", bad)
        assert freeze("invalid") == reserve("invalid", "R", "1") == "UNAVAILABLE"
        assert command("HGET", "invalid", "remaining_v2") == bad
    assert freeze("same") == "FROZEN:0"
    assert freeze("coupon:g9") == freeze("coupon:g9") == "FROZEN:3"
    assert reserve("coupon:g9", "R1", "2") == "RESERVED"
    assert reserve("coupon:g9", "R1", "2", "1") == "CONFLICT"
    assert reserve("coupon:g9", "R1", "1") == "CONFLICT"
    assert reserve("coupon:g9", "new", "1") == "FROZEN"
    assert command("HLEN", "coupon:g9") == "2"
    assert command("HMGET", "coupon:g9", "remaining_v2", "request:R1") == "frozen:3\n001:2"
    print("freeze 3 twice; prior owner replayed; conflict and new request blocked")

    for i in range(16):
        key = f"cut:{i}"
        assert command("HSET", key, "remaining_v2", "5") == "1"
        gate = Barrier(2, timeout=3)

        def attempt(action):
            gate.wait()
            return freeze(key) if action == "stop" else reserve(key, "late", "2")

        with ThreadPoolExecutor(2) as pool:
            stopped, result = pool.map(attempt, ("stop", "take"))
        assert (stopped, result) in (("FROZEN:5", "FROZEN"), ("FROZEN:3", "RESERVED"))
        assert freeze(key) == stopped
        assert reserve(key, "late", "2") == result
        assert reserve(key, "other", "1") == "FROZEN"
        receipt = command("HGET", key, "request:late")
        assert receipt == ("001:2" if result == "RESERVED" else "")
        assert int(stopped.split(":")[1]) + (2 if receipt else 0) == 5
        assert int(command("HLEN", key)) == 1 + bool(receipt)
    print("16 freeze vs reserve races: frozen + reserved = 5; retries stable")



def verify_cutover(call, path):
    import json
    import sqlite3
    from contextlib import closing

    from reconcile import Hold, carry_candidate

    key = "coupon:audit"
    assert call("HSET", key, "remaining_v2", "5") == "1"
    for request, units, owner in (("A", "2", "001"), ("B", "1", "1")):
        assert call("--eval", str(script), key, ",", request, units, owner) == "RESERVED"

    def read_hash(generation):
        return json.loads(call("-3", "--json", "HGETALL", generation))

    def blocked(reason):
        try:
            carry_candidate(path, key, read_hash)
        except Hold as exc:
            assert str(exc) == reason, exc
            return
        raise AssertionError("unexpected quota suggestion")

    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.executescript("""
            CREATE TABLE campaign(generation TEXT PRIMARY KEY, quota INTEGER, closed INTEGER);
            CREATE TABLE issue(generation TEXT, request TEXT, owner TEXT, units INTEGER,
                               status TEXT, PRIMARY KEY(generation, request));
            INSERT INTO campaign VALUES('coupon:audit', 5, 0);
            INSERT INTO issue VALUES('coupon:audit','A','001',2,'issued'),
                                    ('coupon:audit','B','1',1,'pending'),
                                    ('other','B','1',1,'issued');
        """)
        blocked("not frozen")
        assert call("--eval", str(script.with_name("freeze.lua")), key) == "FROZEN:2"
        blocked("unsealed ledger")
        # Fault injection: a premature completion flag must not hide a pending issue.
        db.execute("UPDATE campaign SET closed=1")
        blocked("unresolved reservation")
        db.execute("UPDATE campaign SET closed=0")
        db.execute("UPDATE issue SET status='void' WHERE generation=? AND request='B'", (key,))
        db.execute("UPDATE campaign SET closed=1")

    original = read_hash(key)
    assert carry_candidate(path, key, read_hash) == 3
    assert call("HDEL", key, "request:A") == "1"
    blocked("receipt mismatch")
    # Corrupt just the owner, leaving the total unchanged.
    assert call("HSET", key, "request:A", "1:2") == "1"
    blocked("receipt mismatch")
    # Restore fixture values only, never auto-repair from the other side.
    call("HSET", key, "request:A", "001:2", "request:C", "001:1")
    blocked("unbalanced generation")
    call("HDEL", key, "request:C")
    call("HSET", key, "remaining_v2", "frozen:3")
    blocked("unbalanced generation")
    call("HSET", key, "remaining_v2", "frozen:2")
    assert carry_candidate(path, key, read_hash) == 3
    assert read_hash(key) == original
    print("open, pending, lost, changed owner, extra receipt and wrong balance blocked")
    print("quota=5 issued=2 void=1 frozen=2 candidate=3; replay unchanged")


if not __debug__:
    raise RuntimeError("run without -O")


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
            assert f"process_id:{proc.pid}" in call("INFO", "server").splitlines()
            print("isolated Redis PID", proc.pid, flush=True)
            exercise(call)
            verify_cutover(call, Path(root) / "issue.db")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
