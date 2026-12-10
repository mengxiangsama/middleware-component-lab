from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import signal
import sys
import time

import pymysql
from verify import interrupt, main


def one(cur, sql, params=()):
    cur.execute(sql, params)
    return cur.fetchone()


def lock_cart(cur, buyer):
    return one(cur, "SELECT revision,quantity FROM cart WHERE buyer=%s FOR UPDATE", (buyer,))


def edit(cur, buyer, qty):
    lock_cart(cur, buyer)
    cur.execute("UPDATE cart SET quantity=%s, revision=revision+1 WHERE buyer=%s", (qty, buyer))


def create_quote(conn, buyer, qid):
    conn.begin()
    try:
        with conn.cursor() as cur:
            rev, qty = lock_cart(cur, buyer)
            # Server-side unit price; price/version/expiry outside this lab.
            cur.execute("INSERT INTO quote VALUES (%s,%s,%s,%s,1000)", (qid, buyer, rev, qty))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def submit(conn, buyer, key, qid, *, commit=True):
    conn.begin()
    try:
        with conn.cursor() as cur:
            rev, qty = lock_cart(cur, buyer)
            old = one(cur, """SELECT order_id,quote_id,quantity,amount_cents FROM checkout_order
                               WHERE buyer=%s AND request_key=%s FOR UPDATE""", (buyer, key))
            if old:
                conn.rollback()
                return ("replay", *old) if old[1] == qid else ("key_conflict",)
            q = one(cur, "SELECT revision,quantity,unit_cents FROM quote WHERE quote_id=%s AND buyer=%s",
                    (qid, buyer))
            if q is None or q[:2] != (rev, qty):
                conn.rollback()
                return ("stale",)
            used = one(cur, "SELECT order_id FROM checkout_order WHERE quote_id=%s FOR UPDATE", (qid,))
            if used:
                conn.rollback()
                return ("quote_already_used",)
            cur.execute("UPDATE inventory SET available=available-%s WHERE sku=1 AND available>=%s",
                        (qty, qty))
            if cur.rowcount != 1:
                conn.rollback()
                return ("out_of_stock",)
            cur.execute("INSERT INTO checkout_order(buyer,request_key,quote_id,quantity,amount_cents) "
                        "VALUES (%s,%s,%s,%s,%s)", (buyer, key, qid, qty, qty*q[2]))
            result = ("created", cur.lastrowid, qid, qty, qty*q[2])
        if commit:
            conn.commit()
        return result
    except BaseException:
        conn.rollback()
        raise


def wait_for_cart_lock(cur, blocked, blocker):
    for _ in range(100):
        hit = one(cur, """SELECT 1 FROM performance_schema.data_lock_waits w
            JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
            JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
            JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
            WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s AND l.OBJECT_NAME='cart'""",
                  (blocked, blocker))
        if hit:
            return
        time.sleep(.03)
    raise AssertionError("No observed cart row wait")


def exercise(cfg, _data):
    with (closing(pymysql.connect(**cfg)) as left,
          closing(pymysql.connect(**cfg)) as right,
          closing(pymysql.connect(**cfg)) as monitor,
          left.cursor() as lc, right.cursor() as rc, monitor.cursor() as mc,
          ThreadPoolExecutor(max_workers=1) as pool):
        assert one(mc, "SELECT VERSION()") == ("8.0.46",)
        assert one(mc, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[1]
        mc.execute("CREATE DATABASE cart_quote_lab")
        for cur in (lc, rc, mc):
            cur.execute("USE cart_quote_lab")
            cur.execute("SET SESSION innodb_lock_wait_timeout=6")
        for sql in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if sql.strip():
                mc.execute(sql)
        mc.execute("INSERT INTO cart VALUES(1,1,1),(2,1,1)")
        mc.execute("INSERT INTO inventory VALUES(1,10)")
        create_quote(left, 1, 101)
        create_quote(left, 2, 201)
        left_id = one(lc, "SELECT CONNECTION_ID()")[0]
        right_id = one(rc, "SELECT CONNECTION_ID()")[0]

        # Edit wins: actual row lock wait, then stale checkout leaves both tables untouched.
        left.begin()
        try:
            edit(lc, 1, 3)
            future = pool.submit(submit, right, 1, "first", 101)
            wait_for_cart_lock(mc, right_id, left_id)
            left.commit()
            assert future.result(timeout=7) == ("stale",)
        finally:
            left.rollback()
        assert one(mc, "SELECT available FROM inventory") == (10,)
        assert one(mc, "SELECT COUNT(*) FROM checkout_order") == (0,)
        create_quote(left, 1, 102)
        three = submit(left, 1, "fresh", 102)
        assert three[0] == "created" and three[2:] == (102, 3, 3000), three
        assert submit(left, 1, "another", 102) == ("quote_already_used",)

        # Submit wins: later edits cannot change the committed one-piece order.
        def edit_right():
            right.begin()
            try:
                edit(rc, 2, 3)
                right.commit()
            finally:
                right.rollback()

        try:
            old_one = submit(left, 2, "first", 201, commit=False)
            assert old_one[0] == "created" and old_one[2:] == (201, 1, 1000), old_one
            future = pool.submit(edit_right)
            wait_for_cart_lock(mc, right_id, left_id)
            left.commit()
            future.result(timeout=7)
        finally:
            left.rollback()
        assert one(mc, "SELECT revision,quantity FROM cart WHERE buyer=2") == (2, 3)
        assert submit(left, 2, "first", 201) == ("replay", *old_one[1:])
        create_quote(left, 2, 202)
        assert submit(left, 2, "first", 202) == ("key_conflict",)
        assert submit(left, 2, "other", 102) == ("stale",)
        assert one(mc, "SELECT COUNT(*),SUM(amount_cents) FROM checkout_order") == (2, 4000)
        assert one(mc, "SELECT available FROM inventory") == (6,)
        print("MySQL 8.0.46 TLS: edit wins -> stale, stock 10, no order; fresh quote -> 3 at 3000 cents")
        print("MySQL observed reverse row wait: submit wins -> 1 at 1000 cents; same key replays after edit")
        print("Final: 2 orders, 4000 cents, stock 6; new key cannot reuse unchanged quote")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
