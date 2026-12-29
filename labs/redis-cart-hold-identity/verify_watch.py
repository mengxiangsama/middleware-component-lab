"""Contrast Redis WATCH on a basket hash with WATCH on each expiring SKU key."""
from contextlib import closing
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

import redis
from redis.exceptions import ConnectionError, WatchError

from watch_edit import apply, queue_edit


def rejected(pipe):
    try:
        pipe.execute()
    except WatchError:
        return
    raise AssertionError("watched write unexpectedly committed")


def reply_loss(config, observer):
    """Cut the real client connection around its packed MULTI/SET/EXEC."""
    key = "lab:cart:9:disconnect"
    for fault, stored, replay in [
        ("before", "R|1|1", "UPDATED"),
        ("after", "R|5|2", "STALE"),
        ("race", "R|7|2", "STALE"),
    ]:
        observer.set(key, "R|1|1", px=30_000)
        deadline = observer.execute_command("PEXPIRETIME", key)

        class FaultConnection(redis.Connection):
            def send_packed_command(self, commands, **kwargs):
                packet = list(commands) if not isinstance(commands, bytes) else [commands]
                if b"$4\r\nEXEC\r\n" not in b"".join(packet):
                    return super().send_packed_command(packet, **kwargs)
                if fault == "race":
                    assert apply(observer, key, ("R", 1), 7) == "UPDATED"
                    return super().send_packed_command(packet, **kwargs)
                if fault == "after":
                    super().send_packed_command(packet, **kwargs)
                    end = time.monotonic() + 2
                    while observer.get(key) != stored:
                        if time.monotonic() >= end:
                            raise AssertionError("no committed edit observed")
                        time.sleep(.005)
                # Drop the socket before the pipeline reads any response.
                self.disconnect()
                raise ConnectionError("injected disconnect")

        pool = redis.ConnectionPool(connection_class=FaultConnection, **config)
        try:
            with redis.Redis(connection_pool=pool) as client:
                result = apply(client, key, ("R", 1), 5)
        finally:
            pool.disconnect()
        assert observer.get(key) == stored
        assert apply(observer, key, ("R", 1), 5) == replay
        assert observer.get(key) == ("R|5|2" if fault == "before" else stored)
        assert observer.execute_command("PEXPIRETIME", key) == deadline
        print(f"{fault}: {result}, observed {stored}, replay {replay}, deadline unchanged")
        assert result == ("CONFLICT" if fault == "race" else "UNKNOWN")


def exercise(a, b):
    key = "lab:cart:9:guard"
    a.set(key, "R|1|1", px=30_000)
    deadline = a.execute_command("PEXPIRETIME", key)
    for revision in (True, 1.0, "1", 0, -1, 2147483648):
        try:
            apply(a, key, ("R", revision), 9)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid revision accepted")
        assert a.get(key) == "R|1|1" and a.execute_command("PEXPIRETIME", key) == deadline
    for bad in ("R|1|01", "R|1|１", "R|1|2147483648", "R|0|1", "R|1001|1", "R|1"):
        a.set(key, bad, keepttl=True)
        try:
            apply(a, key, ("R", 1), 9)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid record overwritten")
        assert a.get(key) == bad and a.execute_command("PEXPIRETIME", key) == deadline
    print("PASS rejected 6 invalid revisions and 6 malformed records without changing value or expiry")

    basket = "lab:cart:9:hash"
    lua = a.register_script(Path(__file__).with_name("update_hold.lua").read_text())
    a.set(key, "R|1|2147483646", keepttl=True)
    a.hset(basket, "A", a.get(key))
    assert a.execute_command("HPEXPIREAT", basket, deadline, "FIELDS", 1, "A") == [1]
    for rev, qty, result in [(2147483646, 2, "UPDATED"), (2147483647, 9, "VERSION_LIMIT")]:
        assert apply(a, key, ("R", rev), qty) == result
        assert lua(keys=[basket], args=["A", "R", qty, rev]) == result
        assert a.get(key) == a.hget(basket, "A") == "R|2|2147483647"
        assert a.execute_command("PEXPIRETIME", key) == deadline
        assert a.execute_command("HPEXPIRETIME", basket, "FIELDS", 1, "A") == [deadline]
    print("PASS WATCH and Lua: UPDATED then VERSION_LIMIT, R|2|2147483647, same deadline")

    cart, sku_a, sku_b = "lab:cart:9", "lab:cart:9:A", "lab:cart:9:B"
    a.hset(cart, mapping={"A": "R-A|1|1", "B": "R-B|1|1"})
    with a.pipeline() as p:
        p.watch(cart)
        assert p.hget(cart, "A") == "R-A|1|1"
        b.hset(cart, "B", "R-B|3|2")
        p.multi()
        p.hset(cart, "A", "R-A|2|2")
        rejected(p)
    assert a.hgetall(cart) == {"A": "R-A|1|1", "B": "R-B|3|2"}
    print("PASS WATCH hash: editing B aborted pending A even though field A never changed")

    a.set(sku_a, "R-A|1|1", px=30_000)
    a.set(sku_b, "R-B|1|1", px=30_000)
    absolute = a.execute_command("PEXPIRETIME", sku_a)
    with a.pipeline() as p:
        p.watch(sku_a)
        assert queue_edit(p, sku_a, ("R-A", 1), 2) is None
        assert apply(b, sku_b, ("R-B", 1), 3) == "UPDATED"
        assert p.execute() == [True]
    assert a.mget(sku_a, sku_b) == ["R-A|2|2", "R-B|3|2"]
    assert a.execute_command("PEXPIRETIME", sku_a) == absolute > 0
    print("PASS per-SKU WATCH: B and A both committed; A deadline unchanged")

    with a.pipeline() as p:
        p.watch(sku_a)
        assert queue_edit(p, sku_a, ("R-A", 2), 4) is None
        assert apply(b, sku_a, ("R-A", 2), 5) == "UPDATED"
        rejected(p)
    assert a.get(sku_a) == "R-A|5|3"
    assert apply(a, sku_a, ("R-A", 2), 4) == "STALE"
    with a.pipeline() as p:
        p.watch(sku_a)
        assert queue_edit(p, sku_a, ("R-A", 3), 4) is None
        # Force the fixture's previous hold past due, then create a different hold.
        assert b.execute_command("PEXPIREAT", sku_a, 1)
        assert b.set(sku_a, "R-A2|1|1", nx=True, px=30_000)
        rejected(p)
    new_deadline = a.execute_command("PEXPIRETIME", sku_a)
    assert apply(a, sku_a, ("R-A", 3), 4) == "STALE"
    assert a.get(sku_a) == "R-A2|1|1"
    assert a.execute_command("PEXPIRETIME", sku_a) == new_deadline
    a.persist(sku_b)
    assert apply(a, sku_b, ("R-B", 2), 9) == "NO_DEADLINE"
    print("PASS same SKU conflicts and stale replays rejected; replacing a hold kept its new quantity/deadline")


def main(binary):
    with (tempfile.TemporaryDirectory(prefix="redis-watch-cart-") as work,
          closing(socket.socket()) as sock):
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        with (Path(work) / "server.log").open("w+") as log:
            proc = subprocess.Popen([str(binary), "--bind", "127.0.0.1", "--port", str(port),
                                     "--save", "", "--appendonly", "no", "--dir", work],
                                    stdout=log, stderr=log)
            config = dict(host="127.0.0.1", port=port, socket_timeout=2,
                          socket_connect_timeout=1, decode_responses=True)
            try:
                with redis.Redis(**config) as a, redis.Redis(**config) as b:
                    end = time.monotonic() + 5
                    while proc.poll() is None and time.monotonic() < end:
                        try:
                            if a.ping():
                                break
                        except ConnectionError:
                            time.sleep(.03)
                    else:
                        raise RuntimeError("isolated Redis did not start")
                    server = a.info("server")
                    if server["process_id"] != proc.pid or server["redis_version"] not in {"7.4.2", "7.4.12"}:
                        raise RuntimeError("unexpected Redis process or version")
                    print(f"Redis {server['redis_version']} redis-py {redis.__version__}")
                    exercise(a, b)
                    reply_loss(config, b)
            except BaseException:
                log.seek(0)
                print(log.read()[-2500:], file=sys.stderr)
                raise
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2)


if __name__ == "__main__":
    def interrupted(_sig, _frame):
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, interrupted)
    if not __debug__:
        raise RuntimeError("assertions required")
    main(Path(sys.argv[1]).resolve())
