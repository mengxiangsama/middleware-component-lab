from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from handoff import transfer, transfer_locked
from hold import change, lock_stock, now_ms, release_due
from verify import execute, interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as root:
        version, = execute(root, "SELECT VERSION()")[0]
        assert version.startswith("8.0.46")
        print("MySQL", version)
        execute(root, "CREATE DATABASE stock_handoff")
        execute(root, "USE stock_handoff")
        for name in ("schema.sql", "handoff.sql"):
            for sql in (HERE / name).read_text().split(";"):
                if sql.strip():
                    execute(root, sql)
        execute(root, "INSERT INTO stock VALUES(1,5,5),(2,5,5),(3,5,5)")
        cfg = cfg | {"database": "stock_handoff"}

        def tally(sku):
            rows = execute(root, """
                SELECT free_qty,
                    (SELECT COALESCE(SUM(qty),0) FROM cart_hold WHERE sku=s.sku AND active=1),
                    (SELECT COALESCE(SUM(qty),0) FROM order_reservation WHERE sku=s.sku)
                FROM stock s WHERE sku=%s
            """, (sku,))
            assert sum(rows[0]) == 5, rows
            return tuple(map(int, rows[0]))

        def contend(pool, holder, action, deadline):
            ready = Queue()

            def worker():
                with closing(pymysql.connect(**cfg)) as c:
                    execute(c, "SET SESSION innodb_lock_wait_timeout=8")
                    ready.put(execute(c, "SELECT CONNECTION_ID()")[0][0])
                    return action(c)

            f = pool.submit(worker)
            waiter = ready.get(timeout=4)
            owner_id = execute(holder, "SELECT CONNECTION_ID()")[0][0]
            end = time.monotonic() + 4
            try:
                while time.monotonic() < end:
                    if execute(root, """
                        SELECT 1 FROM performance_schema.data_lock_waits w
                        JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
                        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                        WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                    """, (waiter, owner_id)):
                        break
                    time.sleep(.02)
                else:
                    raise AssertionError("missing real row-lock wait")
                while now_ms(root) < deadline:
                    if time.monotonic() >= end:
                        raise AssertionError("expiry boundary was not reached")
                    time.sleep(.02)
            except BaseException:
                holder.rollback()
                raise
            holder.commit()
            return f.result(timeout=8)

        with closing(pymysql.connect(**cfg)) as c, ThreadPoolExecutor(max_workers=1) as pool:
            _, h1 = change(c, 1, 4, b"cart", 10, 0, 3, ttl_ms=1800)
            assert tally(1) == (2, 3, 0)
            c.begin()
            lock_stock(c, 1)
            status, oid = transfer_locked(c, 1, 4, b"buy", 10, 1, 3)
            assert status == "TRANSFERRED" and tally(1) == (2, 3, 0)
            assert contend(pool, c, lambda w: release_due(w, 1, 4, 10), h1.expires_ms) == 0
            assert tally(1) == (2, 0, 3)
            assert transfer(c, 1, 4, b"buy", 10, 1, 3) == ("REPLAY", oid)
            assert transfer(c, 1, 4, b"buy", 10, 1, 2)[0] == "KEY_CONFLICT"
            assert transfer(c, 1, 4, b"other", 10, 1, 3)[0] == "NO_LIVE_HOLD"

            _, h2 = change(c, 2, 4, b"cart", 20, 0, 3, ttl_ms=1800)
            c.begin()
            lock_stock(c, 2)
            assert contend(pool, c, lambda w: transfer(w, 2, 4, b"late", 20, 1, 3), h2.expires_ms)[0] == "EXPIRED"
            assert release_due(c, 2, 4, 20) == 3
            assert release_due(c, 2, 4, 20) == 0
            assert tally(2) == (5, 0, 0)
            assert change(c, 2, 4, b"new", 21, 0, 1)[0] == "ACCEPTED"
            assert transfer(c, 2, 4, b"late", 20, 1, 3)[0] == "NO_LIVE_HOLD"
            assert release_due(c, 2, 4, 20) == 0 and tally(2) == (4, 1, 0)

            assert change(c, 3, 4, b"cart", 30, 0, 2)[0] == "ACCEPTED"
            assert change(c, 3, 4, b"edit", 30, 1, 3)[0] == "ACCEPTED"
            assert transfer(c, 3, 4, b"buy", 30, 1, 2)[0] == "QUOTE_CHANGED"
            c.begin()
            lock_stock(c, 3)
            assert transfer_locked(c, 3, 4, b"buy", 30, 2, 3)[0] == "TRANSFERRED"
            c.rollback()
            assert tally(3) == (2, 3, 0)
            assert transfer(c, 3, 4, b"buy", 30, 2, 3)[0] == "TRANSFERRED"
            assert tally(3) == (2, 0, 3)
        print("handoff won: free/cart/order=2/0/3, waited expiry returns 0, same-key receipt replays")
        print("checkout waited across expiry: no order, release once free=5, old requests leave new hold alone")
        print("stale revision denied, rollback preserved original hold; retry transfers once")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
