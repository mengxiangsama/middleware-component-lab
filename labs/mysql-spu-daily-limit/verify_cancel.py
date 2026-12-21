"""Synthetic PENDING-only cancellation for daily SPU quota and SKU stock."""
import json
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Event

import pymysql
from verify import interrupt, main
from verify_spu import BEIJING, submit


def cancel(conn, buyer, key, before_commit=None):
    """Cancellation and payment must serialize on the same order."""
    conn.begin()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT state,biz_day,cart_lines FROM checkout "
                        "WHERE buyer=%s AND req=%s FOR UPDATE", (buyer, key))
            row = cur.fetchone()
            if not row or row[0] != "PENDING":
                conn.rollback()
                return row[0] if row else "NOT_FOUND"
            _, day, lines_json = row
            lines = json.loads(lines_json)
            cur.execute("SELECT spu,qty FROM checkout_spu_hold "
                        "WHERE buyer=%s AND req=%s ORDER BY spu", (buyer, key))
            holds = cur.fetchall()
            if not holds or sum(qty for _, qty in holds) != sum(qty for _, qty in lines):
                raise ValueError("missing original SPU allocation")
            for spu, qty in holds:
                cur.execute("UPDATE spu_usage SET used=used-%s "
                            "WHERE buyer=%s AND spu=%s AND biz_day=%s AND used>=%s",
                            (qty, buyer, spu, day, qty))
                if cur.rowcount != 1:
                    raise ValueError("original SPU usage missing or inconsistent")
            for sku, qty in lines:  # submitted in SKU order, not from today's cart
                cur.execute("UPDATE variant SET remaining=remaining+%s WHERE sku=%s", (qty, sku))
                if cur.rowcount != 1:
                    raise ValueError("original SKU missing")
            cur.execute("UPDATE checkout SET state='CANCELLED' WHERE buyer=%s AND req=%s",
                        (buyer, key))
            if before_commit:
                before_commit()
        conn.commit()
        return "APPLIED"
    except BaseException:
        conn.rollback()
        raise


def pay(conn, buyer, key, before_commit=None):
    """Synthetic authoritative payment result, not a payment gateway."""
    conn.begin()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE checkout SET state='PAID' WHERE buyer=%s AND req=%s "
                        "AND state='PENDING'", (buyer, key))
            changed = cur.rowcount
            if before_commit:
                before_commit()
        conn.commit()
        return changed
    except BaseException:
        conn.rollback()
        raise


def exercise(cfg, _data):
    before = datetime(2026, 12, 21, 15, 59, 59, tzinfo=timezone.utc)
    after = datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc)
    old_day, new_day = (x.astimezone(BEIJING).date() for x in (before, after))
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as cur:
        def db(sql, args=None):
            cur.execute(sql, args)
            return cur.fetchall()

        print("MySQL", db("SELECT VERSION()")[0][0])
        db("CREATE DATABASE spu_cancel")
        db("USE spu_cancel")
        for sql in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if sql.strip():
                db(sql)
        db("INSERT INTO variant VALUES (11,100,10),(12,100,10),(21,200,10)")

        def usage(buyer, day):
            return db("SELECT spu,used FROM spu_usage WHERE buyer=%s AND biz_day=%s ORDER BY spu",
                      (buyer, day))

        def stock():
            return tuple(n for (n,) in db("SELECT remaining FROM variant ORDER BY sku"))

        def state(buyer, key):
            return db("SELECT state FROM checkout WHERE buyer=%s AND req=%s", (buyer, key))[0][0]

        def race(buyer, key, first, second):
            entered, locked, release = Event(), Event(), Event()
            ids = {}

            def hold():
                locked.set()
                if not release.wait(10):
                    raise TimeoutError("release signal missing")

            def op(i, fn):
                with closing(pymysql.connect(**cfg, database="spu_cancel")) as cn, cn.cursor() as c:
                    c.execute("SELECT CONNECTION_ID()")
                    ids[i] = c.fetchone()[0]
                    if i == 1:
                        entered.set()
                    return fn(cn, buyer, key, hold if i == 0 else None)

            with ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(op, 0, first)
                try:
                    assert locked.wait(4), "first transition never reached commit gate"
                    b = pool.submit(op, 1, second)
                    assert entered.wait(4), "second transition never started"
                    deadline = time.monotonic() + 4
                    while time.monotonic() < deadline and not b.done():
                        if db("""SELECT 1 FROM performance_schema.data_lock_waits w
                           JOIN performance_schema.data_locks l
                             ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                           JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                           JOIN performance_schema.threads h ON h.THREAD_ID=w.BLOCKING_THREAD_ID
                           WHERE l.OBJECT_SCHEMA='spu_cancel' AND l.OBJECT_NAME='checkout'
                             AND r.PROCESSLIST_ID=%s AND h.PROCESSLIST_ID=%s""", (ids[1], ids[0])):
                            break
                        time.sleep(.025)
                    else:
                        raise AssertionError("expected transitions to wait on same checkout")
                finally:
                    release.set()
                return a.result(10), b.result(10)

        assert submit(admin, 7, b"old", [(11, 1), (12, 1), (21, 1)], before) == ("accepted", old_day)
        assert submit(admin, 7, b"new", [(12, 2)], after) == ("accepted", new_day)
        # Only simulates a mapping change after submission; no concurrent catalog publisher.
        db("UPDATE variant SET spu=300 WHERE sku=11")
        assert usage(7, old_day) == ((100, 2), (200, 1))
        assert usage(7, new_day) == ((100, 2),)
        assert stock() == (9, 7, 9)
        assert race(7, b"old", cancel, pay) == ("APPLIED", 0)
        assert cancel(admin, 7, b"old") == "CANCELLED"
        assert submit(admin, 7, b"old", [(11, 1), (12, 1), (21, 1)], after) == ("replay", old_day)
        assert state(7, b"old") == "CANCELLED"
        assert usage(7, old_day) == ((100, 0), (200, 0))
        assert usage(7, new_day) == ((100, 2),)
        assert stock() == (10, 8, 10)
        print("cancel wins: old SPU usage 2/1 -> 0/0; new day remains 2; stock 9/7/9 -> 10/8/10; replay unchanged")

        assert race(7, b"new", pay, cancel) == (1, "PAID")
        assert state(7, b"new") == "PAID"
        assert usage(7, new_day) == ((100, 2),)
        assert stock() == (10, 8, 10)
        print("pay wins: cancel waited then saw PAID; new day usage and SKU stock unchanged")

        assert submit(admin, 8, b"bad", [(12, 1), (21, 1)], after) == ("accepted", new_day)
        db("UPDATE spu_usage SET used=0 WHERE buyer=8 AND spu=200")  # synthetic ledger inconsistency
        try:
            cancel(admin, 8, b"bad")
        except ValueError as err:
            assert str(err) == "original SPU usage missing or inconsistent"
        else:
            raise AssertionError("inconsistent bucket unexpectedly accepted")
        assert usage(8, new_day) == ((100, 1), (200, 0))
        assert state(8, b"bad") == "PENDING"
        assert stock() == (10, 7, 9)
        print("bad second SPU bucket: first debit rolled back; original stock and PENDING unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without Python optimization; assertions are required")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
