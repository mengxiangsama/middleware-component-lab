"""Synthetic policy: at most two units per buyer/SPU/Beijing day."""
import json
import signal
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from zoneinfo import ZoneInfo

import pymysql
from verify import interrupt, main

CAP = 2
BEIJING = ZoneInfo("Asia/Shanghai")


def submit(conn, buyer, key, cart, now, acquired=None):
    if not cart or now.utcoffset() is None:
        raise ValueError("empty cart or missing timezone")
    normalized = Counter()
    for sku, qty in cart:
        if type(sku) is not int or type(qty) is not int or sku <= 0 or qty <= 0:
            raise ValueError("invalid cart line")
        normalized[sku] += qty
    lines = [[sku, normalized[sku]] for sku in sorted(normalized)]
    day = now.astimezone(BEIJING).date()
    conn.begin()
    try:
        with conn.cursor() as cur:
            try:
                cur.execute("INSERT INTO checkout (buyer,req,biz_day,cart_lines) VALUES (%s,%s,%s,%s)",
                            (buyer, key, day, json.dumps(lines)))
            except pymysql.err.IntegrityError as err:
                if err.args[0] != 1062:
                    raise
                conn.rollback()
                cur.execute("SELECT biz_day,cart_lines FROM checkout WHERE buyer=%s AND req=%s",
                            (buyer, key))
                original = cur.fetchone()
                if original and json.loads(original[1]) == lines:
                    return ("replay", original[0])
                return ("conflict", None)

            # In this lab SKU -> SPU is immutable and resolved by the server.
            # Production must pin/recheck this mapping if reassignment is allowed.
            by_spu = Counter()
            for sku, qty in lines:
                cur.execute("SELECT spu FROM variant WHERE sku=%s", (sku,))
                item = cur.fetchone()
                if not item:
                    conn.rollback()
                    return ("stock", day)
                by_spu[item[0]] += qty
            for spu, qty in sorted(by_spu.items()):
                bucket = (buyer, spu, day)
                cur.execute("INSERT INTO spu_usage VALUES (%s,%s,%s,0) "
                            "ON DUPLICATE KEY UPDATE used=used", bucket)
                cur.execute("UPDATE spu_usage SET used=used+%s "
                            "WHERE buyer=%s AND spu=%s AND biz_day=%s AND used+%s<=%s",
                            (qty, *bucket, qty, CAP))
                if cur.rowcount != 1:
                    conn.rollback()
                    return ("limit", day)
                cur.execute("INSERT INTO checkout_spu_hold VALUES (%s,%s,%s,%s)",
                            (buyer, key, spu, qty))
            for sku, qty in lines:
                cur.execute("UPDATE variant SET remaining=remaining-%s "
                            "WHERE sku=%s AND remaining>=%s", (qty, sku, qty))
                if cur.rowcount != 1:
                    conn.rollback()
                    return ("stock", day)
            if acquired:
                acquired()
        conn.commit()
        return ("accepted", day)
    except BaseException:
        conn.rollback()
        raise


def exercise(cfg, _data):
    before = datetime(2026, 12, 16, 15, 59, 59, tzinfo=timezone.utc)
    after = datetime(2026, 12, 16, 16, 0, tzinfo=timezone.utc)
    day, tomorrow = (t.astimezone(BEIJING).date() for t in (before, after))
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as cur:
        def db(sql, args=None):
            cur.execute(sql, args)
            return cur.fetchall()

        print("MySQL", db("SELECT VERSION()")[0][0])
        db("CREATE DATABASE spu_lab")
        db("USE spu_lab")
        for statement in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if statement.strip():
                db(statement)
        db("INSERT INTO variant VALUES (11,100,5),(12,100,6),(13,100,0),(21,200,7)")

        assert submit(admin, 7, b"cart", [(11,1),(12,2)], before) == ("limit", day)
        assert db("SELECT * FROM spu_usage") == ()
        assert db("SELECT * FROM checkout") == ()
        assert db("SELECT remaining FROM variant ORDER BY sku") == ((5,),(6,),(0,),(7,))
        print("One cart: 1 red + 2 blue exceeds shared cap 2; no usage, order, or stock change")

        ready, waiting, release = Event(), Event(), Event()
        conn_ids = {}

        def hold():
            ready.set()
            if not release.wait(10):
                raise TimeoutError("release signal missing")

        def order(key, cart, gate=None):
            with closing(pymysql.connect(**cfg, database="spu_lab")) as conn, conn.cursor() as c:
                c.execute("SELECT CONNECTION_ID()")
                conn_ids[key] = c.fetchone()[0]
                if key == b"B":
                    waiting.set()
                return submit(conn, 7, key, cart, before, gate)

        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(order, b"A", [(11,1),(11,1)], hold)
            try:
                assert ready.wait(4)
                b = pool.submit(order, b"B", [(12,1)])
                assert waiting.wait(4)
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline and not b.done():
                    if db("""SELECT 1 FROM performance_schema.data_lock_waits w
                         JOIN performance_schema.data_locks l
                           ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                         JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                         JOIN performance_schema.threads h ON h.THREAD_ID=w.BLOCKING_THREAD_ID
                         WHERE l.OBJECT_SCHEMA='spu_lab' AND l.OBJECT_NAME='spu_usage'
                           AND r.PROCESSLIST_ID=%s AND h.PROCESSLIST_ID=%s""",
                           (conn_ids[b"B"], conn_ids[b"A"])):
                        break
                    time.sleep(.03)
                else:
                    raise AssertionError("expected both checkouts to contend on the shared SPU row")
            finally:
                release.set()
            assert a.result(10) == ("accepted", day)
            assert b.result(10) == ("limit", day)
        assert db("SELECT buyer,spu,used FROM spu_usage") == ((7,100,2),)
        assert db("SELECT req FROM checkout") == ((b"A",),)
        assert db("SELECT remaining FROM variant WHERE sku IN (11,12) ORDER BY sku") == ((3,),(6,))
        print("Separate carts, different variants: B actually waited on A's SPU row, then rejected; stocks 3/6")

        assert submit(admin, 7, b"A", [(11,2)], after) == ("replay", day)
        assert submit(admin, 7, b"A", [(12,2)], after) == ("conflict", None)
        assert db("SELECT used FROM spu_usage WHERE biz_day=%s", (tomorrow,)) == ()
        assert submit(admin, 7, b"C", [(11,1),(13,1),(21,1)], after) == ("stock", tomorrow)
        assert db("SELECT used FROM spu_usage WHERE biz_day=%s", (tomorrow,)) == ()
        assert db("SELECT req FROM checkout WHERE req=%s", (b"C",)) == ()
        assert db("SELECT remaining FROM variant ORDER BY sku") == ((3,),(6,),(0,),(7,))
        assert submit(admin, 7, b"D", [(12,2),(21,1)], after) == ("accepted", tomorrow)
        assert db("SELECT spu,used FROM spu_usage WHERE biz_day=%s ORDER BY spu",
                  (tomorrow,)) == ((100,2),(200,1))
        print("Next-day replay kept old date; later out-of-stock rolled back earlier stock, both quotas and checkout; fresh order OK")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
