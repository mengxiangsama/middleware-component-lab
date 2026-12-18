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


def exercise(a, b):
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
                    assert a.info("server")["redis_version"] == "7.4.12"
                    exercise(a, b)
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
    main(Path(sys.argv[1]).resolve())
