"""Verify pending-order daily purchase quotas on two independent MySQL sessions."""
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from threading import Event
from zoneinfo import ZoneInfo

import pymysql
from verify import interrupt, main

BEIJING = ZoneInfo("Asia/Shanghai")
CAP = 1  # Synthetic policy, fixed per buyer/SKU/Beijing day.


def reserve(conn, member, key, sku, qty, admitted_at, hold=None):
    if not 1 <= qty <= CAP or admitted_at.utcoffset() is None:
        raise ValueError("invalid quantity or admission instant")
    day = admitted_at.astimezone(BEIJING).date()
    bucket = (member, sku, day)
    conn.begin()
    try:
        with conn.cursor() as cur:
            try:
                cur.execute("INSERT INTO reservation VALUES (%s,%s,%s,%s,%s,'pending')",
                            (member, key, sku, qty, day))
            except pymysql.err.IntegrityError as err:
                if err.args[0] != 1062:
                    raise
                conn.rollback()
                cur.execute("SELECT sku,qty,biz_day,state FROM reservation "
                            "WHERE member_id=%s AND request_key=%s", (member, key))
                old = cur.fetchone()
                if old is None or old[:2] != (sku, qty):
                    return ("conflict", None)
                return ("replay:" + old[3], old[2])
            cur.execute("INSERT INTO daily_use VALUES (%s,%s,%s,0) "
                        "ON DUPLICATE KEY UPDATE used=used", bucket)
            cur.execute("UPDATE daily_use SET used=used+%s "
                        "WHERE member_id=%s AND sku=%s AND biz_day=%s AND used+%s<=%s",
                        (qty, *bucket, qty, CAP))
            if cur.rowcount != 1:
                conn.rollback()
                return ("limit", day)
            cur.execute("UPDATE stock SET remaining=remaining-%s WHERE sku=%s AND remaining>=%s",
                        (qty, sku, qty))
            if cur.rowcount != 1:
                conn.rollback()
                return ("stock", day)
            if hold:
                hold()
        conn.commit()
        return ("reserved", day)
    except BaseException:
        conn.rollback()
        raise


def cancel(conn, member, key):
    conn.begin()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT sku,qty,biz_day,state FROM reservation "
                        "WHERE member_id=%s AND request_key=%s FOR UPDATE", (member, key))
            row = cur.fetchone()
            if row is None or row[3] != "pending":
                conn.rollback()
                return False
            sku, qty, original_day, _ = row
            cur.execute("UPDATE daily_use SET used=used-%s WHERE member_id=%s AND sku=%s "
                        "AND biz_day=%s AND used>=%s", (qty, member, sku, original_day, qty))
            if cur.rowcount != 1:
                raise RuntimeError("missing original quota reservation; reconcile")
            cur.execute("UPDATE stock SET remaining=remaining+%s WHERE sku=%s", (qty, sku))
            if cur.rowcount != 1:
                raise RuntimeError("missing reserved SKU; reconcile")
            cur.execute("UPDATE reservation SET state='cancelled' WHERE member_id=%s AND request_key=%s",
                        (member, key))
        conn.commit()
        return True
    except BaseException:
        conn.rollback()
        raise


def exercise(cfg, _data):
    before = datetime.fromisoformat("2026-12-10T15:59:59.999+00:00")
    after = datetime.fromisoformat("2026-12-10T16:00:00+00:00")
    old_day, next_day = (x.astimezone(BEIJING).date() for x in (before, after))
    assert str(old_day) == "2026-12-10" and str(next_day) == "2026-12-11"
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as cur:
        cur.execute("SELECT VERSION()")
        print(f"MySQL {cur.fetchone()[0]}; 北京日期 {old_day} -> {next_day}")
        cur.execute("CREATE DATABASE daily_lab DEFAULT CHARACTER SET utf8mb4")
        cur.execute("USE daily_lab")
        for statement in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if statement.strip():
                cur.execute(statement)
        cur.execute("INSERT INTO stock VALUES (1,3),(2,0)")

        def query(sql, params=None):
            cur.execute(sql, params)
            return cur.fetchall()

        def invoke(key, hold=None):
            with closing(pymysql.connect(**cfg, database="daily_lab")) as conn:
                return reserve(conn, 42, key, 1, 1, before, hold)

        ready, release = Event(), Event()

        def hold():
            ready.set()
            if not release.wait(8):
                raise RuntimeError("test transaction not released")

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(invoke, "A", hold)
            try:
                assert ready.wait(4)
                second = pool.submit(invoke, "B")
                deadline = time.monotonic() + 4
                found = False
                while time.monotonic() < deadline and not second.done():
                    found = bool(query("""SELECT 1 FROM performance_schema.data_lock_waits w
                                          JOIN performance_schema.data_locks l
                                            ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                                          WHERE l.OBJECT_SCHEMA='daily_lab'
                                            AND l.OBJECT_NAME='daily_use'"""))
                    if found:
                        break
                    time.sleep(0.03)
                assert found, "second checkout must actually wait on the daily quota row"
            finally:
                release.set()
            assert first.result(10) == ("reserved", old_day)
            assert second.result(10) == ("limit", old_day)
        assert query("SELECT request_key FROM reservation") == (("A",),)
        assert query("SELECT remaining FROM stock WHERE sku=1") == ((2,),)
        print("Same day A and B use different keys: real quota-row wait; A reserved, B rejected; 2 stock left")

        assert reserve(admin, 42, "A", 1, 1, after) == ("replay:pending", old_day)
        assert reserve(admin, 42, "A", 2, 1, after) == ("conflict", None)
        assert reserve(admin, 42, "C", 1, 1, after) == ("reserved", next_day)
        assert cancel(admin, 42, "A") and not cancel(admin, 42, "A")
        assert reserve(admin, 42, "A", 1, 1, after) == ("replay:cancelled", old_day)
        assert reserve(admin, 42, "D", 1, 1, after) == ("limit", next_day)
        assert query("SELECT biz_day,used FROM daily_use WHERE member_id=42 AND sku=1 ORDER BY biz_day") \
            == ((old_day, 0), (next_day, 1))
        assert query("SELECT remaining FROM stock WHERE sku=1") == ((2,),)
        print("After midnight retry A kept old day; C reserved next day; cancelling A twice releases old day once (0/1)")

        assert reserve(admin, 42, "E", 2, 1, after) == ("stock", next_day)
        assert query("SELECT used FROM daily_use WHERE member_id=42 AND sku=2") == ()
        assert query("SELECT request_key FROM reservation WHERE request_key IN ('B','D','E')") == ()
        assert reserve(admin, 43, "C", 1, 1, after) == ("reserved", next_day)
        assert query("SELECT remaining FROM stock WHERE sku=1") == ((1,),)
        print("No-stock E leaves no quota/order; a different buyer with key C uses its own quota")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
