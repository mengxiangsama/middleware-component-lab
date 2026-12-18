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


def create_quote(conn, buyer, qid, *, ttl_us=3_600_000_000):
    conn.begin()
    try:
        with conn.cursor() as cur:
            rev, qty = lock_cart(cur, buyer)
            # Store a UTC deadline after acquiring the cart lock.
            cur.execute("INSERT INTO quote VALUES (%s,%s,%s,%s,1000,"
                        "TIMESTAMPADD(MICROSECOND,%s,UTC_TIMESTAMP(6)))",
                        (qid, buyer, rev, qty, ttl_us))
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
            q = one(cur, "SELECT revision,quantity,unit_cents,expires_utc FROM quote WHERE quote_id=%s AND buyer=%s",
                    (qid, buyer))
            if q is None or q[:2] != (rev, qty):
                conn.rollback()
                return ("stale",)
            used = one(cur, "SELECT order_id FROM checkout_order WHERE quote_id=%s FOR UPDATE", (qid,))
            if used:
                conn.rollback()
                return ("quote_already_used",)
            stock = one(cur, "SELECT available FROM inventory WHERE sku=1 FOR UPDATE")
            # A time function in the locking SELECT would use its start time.
            fresh, = one(cur, "SELECT UTC_TIMESTAMP(6) < %s", (q[3],))
            if not fresh:
                conn.rollback()
                return ("quote_expired",)
            if stock is None or stock[0] < qty:
                conn.rollback()
                return ("out_of_stock",)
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


def wait_for_lock(cur, blocked, blocker, table="cart"):
    for _ in range(100):
        hit = one(cur, """SELECT 1 FROM performance_schema.data_lock_waits w
            JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
            JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
            JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
            WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s AND l.OBJECT_NAME=%s""",
                  (blocked, blocker, table))
        if hit:
            return
        time.sleep(.03)
    raise AssertionError(f"No observed {table} row wait")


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
            wait_for_lock(mc, right_id, left_id)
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
            wait_for_lock(mc, right_id, left_id)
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
        exercise_deadline(left, right, mc, pool, left_id, right_id)


def exercise_deadline(left, right, mc, pool, left_id, right_id):
    def live(qid):
        return one(mc, "SELECT UTC_TIMESTAMP(6) < expires_utc FROM quote WHERE quote_id=%s", (qid,)) == (1,)

    def wait_expired(qid):
        stop = time.monotonic() + 5
        while live(qid):
            assert time.monotonic() < stop, "deadline not reached in database"
            time.sleep(.02)

    mc.execute("INSERT INTO cart VALUES(3,1,1)")
    # First accept one order before its deadline. Its replay must not consult inventory.
    create_quote(left, 3, 301, ttl_us=2_000_000)
    valid = submit(left, 3, "accepted", 301)
    assert valid[0] == "created" and valid[2:] == (301, 1, 1000)
    wait_expired(301)

    # Cover both roots: waiting for edits and waiting for a competing SKU operation.
    for qid, table in ((302, "cart"), (303, "inventory")):
        create_quote(left, 3, qid, ttl_us=2_000_000)
        with left.cursor() as lc:
            left.begin()
            try:
                if table == "cart":
                    lock_cart(lc, 3)
                else:
                    one(lc, "SELECT available FROM inventory WHERE sku=1 FOR UPDATE")
                    # This existing order's replay returns even while another connection owns SKU.
                    replay = pool.submit(submit, right, 3, "accepted", 301)
                    assert replay.result(timeout=1) == ("replay", *valid[1:])
                future = pool.submit(submit, right, 3, f"late-{qid}", qid)
                wait_for_lock(mc, right_id, left_id, table)
                assert live(qid), "wait began after expiry"
                wait_expired(qid)
                left.commit()
                assert future.result(timeout=4) == ("quote_expired",)
            finally:
                left.rollback()
        assert one(mc, "SELECT available FROM inventory WHERE sku=1") == (5,)
        assert one(mc, "SELECT count(*),sum(amount_cents) FROM checkout_order") == (3, 5000)
        print(f"PASS waited on {table} before deadline; after deadline no order or stock change")

    # Fresh quote can be explicitly confirmed with a new request.
    create_quote(left, 3, 304)
    new = submit(right, 3, "new-confirmation", 304)
    assert new[0] == "created" and new[2:] == (304, 1, 1000)
    assert one(mc, "SELECT available FROM inventory WHERE sku=1") == (4,)
    assert one(mc, "SELECT count(*),sum(amount_cents) FROM checkout_order") == (4, 6000)
    assert submit(right, 3, "accepted", 301) == ("replay", *valid[1:])
    print("PASS expired quote replay returned original order; fresh confirmation alone consumed one unit")



if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
