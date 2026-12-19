"""Isolated MySQL example. Integer expiry timestamps and synthetic payments only."""
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pymysql
from pymysql.constants import CLIENT
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
SCAN, CLOSE, PAY = ((HERE / name).read_text() for name in ("scan.sql", "close.sql", "pay.sql"))
CUTOFF = 1800


class ReservationInconsistent(ValueError):
    pass


class ReleaseMismatch(AssertionError):
    """Explicit invariant failure, including when Python runs with -O."""


def attempt_close(conn, order_id, cutoff, *, fail_after_first=False):
    """Run inside a transaction owned by the caller; exceptions must roll it all back."""
    if conn.client_flag & CLIENT.FOUND_ROWS:
        raise ValueError("close requires changed rows, not CLIENT_FOUND_ROWS")
    with conn.cursor() as cur:
        if cur.execute(CLOSE, (order_id, cutoff)) != 1:
            return False
        cur.execute("SELECT sku_id,quantity,released FROM reservation "
                    "WHERE order_id=%s ORDER BY sku_id FOR UPDATE", (order_id,))
        held = cur.fetchall()
        if not held or any(row[2] for row in held):
            raise ReservationInconsistent("reservation does not match a pending stocked order")
        for index, (sku, units, _) in enumerate(held):
            changed = cur.execute(
                "UPDATE sku_stock SET available=available+%s WHERE sku_id=%s", (units, sku))
            if changed != 1:
                raise ReleaseMismatch("stock release did not change one row")
            changed = cur.execute(
                "UPDATE reservation SET released=TRUE "
                "WHERE order_id=%s AND sku_id=%s AND released=FALSE", (order_id, sku))
            if changed != 1:
                raise ReleaseMismatch("reservation release did not change one row")
            if fail_after_first and index == 0:
                raise RuntimeError("injected failure after first SKU")
        return True


def attempt_payment(conn, order_id, paid_at):
    """Example changes only a local status. No bank or provider is contacted."""
    with conn.cursor() as cur:
        return cur.execute(PAY, (order_id, paid_at)) == 1


def commit_attempt(conn, op, order, at):
    conn.begin()
    try:
        out = op(conn, order, at)
        conn.commit()
        return out
    except BaseException:
        conn.rollback()
        raise


def check(condition, detail="unexpected order or inventory state"):
    """Keep the lab checks active under python -O as well."""
    if not condition:
        raise AssertionError(detail)


def read(conn, sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def state(conn, order):
    status, = read(conn, "SELECT status FROM shop_order WHERE id=%s", (order,))[0]
    rows = read(conn, "SELECT r.released, s.available FROM reservation r "
                      "JOIN sku_stock s ON r.sku_id=s.sku_id WHERE r.order_id=%s "
                      "ORDER BY r.sku_id", (order,))
    return status, rows


def await_blocking(observer, waiter_id, owner_id):
    until = time.monotonic() + 4
    while time.monotonic() < until:
        rows = read(observer, """
            SELECT 1 FROM performance_schema.data_lock_waits w
            JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
            JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
            WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
        """, (waiter_id, owner_id))
        if rows:
            return
        time.sleep(.02)
    raise AssertionError("the losing transaction was not observed waiting in InnoDB")


def race(config, observer, order, first, second, *, commit_first=True):
    def contender():
        with closing(pymysql.connect(**config)) as db:
            return commit_attempt(db, second[0], order, second[1])

    # Start first and hold the lock without relying on a timing sleep.
    with closing(pymysql.connect(**config)) as db:
        db.begin()
        check(first[0](db, order, first[1]))
        dbid = db.thread_id()
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(contender)
            try:
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline:
                    blocker = read(observer, """
                        SELECT a.PROCESSLIST_ID FROM performance_schema.data_lock_waits w
                        JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
                        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                        WHERE b.PROCESSLIST_ID=%s
                    """, (dbid,))
                    if blocker:
                        await_blocking(observer, blocker[0][0], dbid)
                        break
                    if running.done():
                        raise AssertionError("competitor exited instead of waiting")
                    time.sleep(.02)
                else:
                    raise AssertionError("InnoDB wait not observed")
            finally:
                db.commit() if commit_first else db.rollback()
            return running.result(timeout=8)


def run(config, _data, *, expected_version="8.0.46"):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        cur.execute("CREATE DATABASE timeout_lab")
    config = dict(config, database="timeout_lab")
    with closing(pymysql.connect(**config)) as db, db.cursor() as c:
        c.execute("SELECT VERSION(),@@transaction_isolation")
        check(c.fetchone() == (expected_version, "REPEATABLE-READ"))
        c.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        check(c.fetchone()[1])
        for ddl in (HERE / "schema.sql").read_text().split(";"):
            if ddl.strip():
                c.execute(ddl)
        for oid, expiry in [(1,1800),(2,1800),(3,1700),(4,1800),(5,1801),(6,1800)]:
            c.execute("INSERT INTO shop_order VALUES (%s,'PENDING',%s)",(oid,expiry))
            c.executemany("INSERT INTO sku_stock VALUES (%s,%s)", [(oid*10+1,7),(oid*10+2,11)])
            c.executemany("INSERT INTO reservation(order_id,sku_id,quantity) VALUES (%s,%s,%s)",
                          [(oid,oid*10+1,3),(oid,oid*10+2,4)])
        pending = ((0,7),(0,11))
        released = ((1,10),(1,15))
        before = read(db, SCAN, (CUTOFF,-1,-1,0,3))
        check(before == ((3,1700),(1,1800),(2,1800)), before)
        check(read(db, SCAN, (CUTOFF,1800,1800,2,3)) == ((4,1800),(6,1800)))
        cl = (attempt_close,CUTOFF)
        pa = (attempt_payment,CUTOFF-1)
        check(not race(config,db,1,pa,cl) and state(db,1) == ("PAID",pending))
        check(not race(config,db,2,cl,pa) and state(db,2) == ("CLOSED",released))
        check(not race(config,db,3,cl,cl) and state(db,3) == ("CLOSED",released))
        check(race(config,db,6,cl,cl,commit_first=False) and state(db,6) == ("CLOSED",released))
        check(not commit_attempt(db,attempt_close,5,CUTOFF))
        check(not commit_attempt(db,attempt_payment,5,1801))
        check(state(db,5) == ("PENDING",pending))
        check(state(db,4) == ("PENDING",pending))
        try:
            commit_attempt(db,lambda *a: attempt_close(*a,fail_after_first=True),4,CUTOFF)
        except RuntimeError as error:
            check(str(error) == "injected failure after first SKU")
        else:
            raise AssertionError("expected rollback")
        with closing(pymysql.connect(**config)) as observer:
            check(state(observer,4) == ("PENDING",pending))
            check(read(observer,SCAN,(CUTOFF,-1,-1,0,8)) == ((4,1800),))
        check(commit_attempt(db,attempt_close,4,CUTOFF))
        check(not commit_attempt(db,attempt_close,4,CUTOFF))
        check(state(db,4) == ("CLOSED",released))
        check(read(db,SCAN,(CUTOFF,-1,-1,0,8)) == ())
        print(f"MySQL {expected_version} / InnoDB / REPEATABLE-READ / TLS")
        print("PASS: payment wins 7/11; close wins 10/15 once; both close races waited;")
        print("      first-SKU failure restored PENDING 7/11; re-scan then CLOSED 10/15;")
        print("      cutoff inclusive for close, exclusive for pay; cursor and not-due unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=run)
