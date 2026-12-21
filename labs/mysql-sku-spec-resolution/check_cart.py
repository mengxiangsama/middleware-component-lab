"""Observe real InnoDB waits, committed rows and rejected writes on a private server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, ExitStack
import json
from pathlib import Path
import time

import pymysql

from cart import Result, add, view
from check import COLOR, FULL, GRAY, S45, S46, SIZE, WHITE
from selection import check_for_add, find

NEXT = [[COLOR, WHITE], [SIZE, S46]]


def sql(db, statement, args=()):
    with db.cursor() as cur:
        cur.execute(statement, args)
        return cur.fetchall()


def wait_for(observer, waiter, blocker, table, pending):
    end = time.monotonic() + 6
    while not sql(observer, """
        SELECT 1 FROM performance_schema.data_lock_waits w
        JOIN information_schema.innodb_trx r ON r.trx_id=w.REQUESTING_ENGINE_TRANSACTION_ID
        JOIN information_schema.innodb_trx b ON b.trx_id=w.BLOCKING_ENGINE_TRANSACTION_ID
        JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
        WHERE r.trx_mysql_thread_id=%s AND b.trx_mysql_thread_id=%s
          AND l.OBJECT_SCHEMA='sku_selection' AND l.OBJECT_NAME=%s
    """, (waiter.thread_id(), blocker.thread_id(), table)):
        if pending.done():
            raise AssertionError(f"finished before observed wait on {table}: {pending.result()}")
        if time.monotonic() > end:
            raise AssertionError(f"did not observe wait on {table}")
        time.sleep(0.15)


def install(db):
    for statement in Path(__file__).with_name("cart.sql").read_text().split(";"):
        if statement.strip():
            sql(db, statement)
    sql(db, "INSERT INTO cart_owner (tenant,buyer) VALUES (7,1),(7,2),(8,1)")
    for product in range(201, 207):
        sql(db, "INSERT INTO product VALUES (7,%s,1)", (product,))
        for axis in (COLOR, SIZE):
            sql(db, "INSERT INTO axis VALUES (7,%s,%s)", (product, axis))
        for axis, value in FULL + [[SIZE, S46]]:
            sql(db, "INSERT INTO allowed_value VALUES (7,%s,%s,%s)", (product, axis, value))
        sql(db, "INSERT INTO sku VALUES (7,%s,501,1,4)", (product,))
        for axis, value in FULL:
            sql(db, "INSERT INTO sku_value VALUES (7,%s,501,%s,%s)", (product, axis, value))


def publish(db, product):
    db.begin()
    sql(db, "UPDATE product SET revision=2 WHERE tenant=7 AND product_id=%s", (product,))
    sql(db, """UPDATE sku_value SET value_id=%s
               WHERE tenant=7 AND product_id=%s AND sku_id=501 AND axis_id=%s""",
        (S46, product, SIZE))


def lines(db, product):
    rows = sql(db, """SELECT revision, selection, quantity FROM cart_line
                      WHERE tenant=7 AND buyer=1 AND product_id=%s ORDER BY revision""", (product,))
    return [(rev, dict(json.loads(pairs))[SIZE], qty) for rev, pairs, qty in rows]


def receipt(db, key):
    return sql(db, """SELECT sku_id, quantity_after FROM cart_add_receipt
                      WHERE tenant=7 AND buyer=1 AND request_id=%s""", (key,))


def stale_snapshot(reader, editor):
    sql(reader, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    reader.begin()
    with reader.cursor() as cur:
        assert find(cur, 7, 201, FULL, exact=True) == ((501, 4),)
        publish(editor, 201)
        editor.commit()
        # Negative control: the lock sees revision 2, the earlier snapshot still maps 45.
        assert check_for_add(cur, 7, 201, 2, FULL, 501) == ("eligible", 501, 4)
        try:
            add(reader, 7, 1, "mixed", 201, 2, FULL, chosen=501)
        except ValueError:
            pass
        else:
            raise AssertionError("accepted a borrowed transaction")
    reader.rollback()
    assert add(reader, 7, 1, "mixed", 201, 2, FULL, chosen=501).status == "no_exact_match"
    assert not lines(editor, 201) and not receipt(editor, "mixed")
    print("CONTROL mixed snapshot=eligible(501), fresh revision 2 + size 45=no_exact_match")


def publisher_first(pool, observer, reader, editor):
    publish(editor, 202)
    pending = pool.submit(add, reader, 7, 1, "old", 202, 1, FULL, chosen=501)
    try:
        wait_for(observer, reader, editor, "product", pending)
    finally:
        editor.commit()
    assert pending.result() == Result("refresh")
    assert not lines(observer, 202) and not receipt(observer, "old")
    print("CART publisher first: wait=product refresh lines=0 receipts=0")


def add_first(pool, observer, writer, retry, editor, blocker, rival):
    # Hold only the SKU to park the first add after it has locked the cart and product.
    blocker.begin()
    sql(blocker, "SELECT stock FROM sku WHERE tenant=7 AND product_id=203 AND sku_id=501 FOR UPDATE")
    first = pool.submit(add, writer, 7, 1, "tap", 203, 1, FULL, chosen=501)
    try:
        wait_for(observer, writer, blocker, "sku", first)
        repeat = pool.submit(add, retry, 7, 1, "tap", 203, 1, FULL[::-1], chosen=501)
        conflict = pool.submit(add, rival, 7, 1, "tap", 203, 1, FULL, chosen=501, delta=2)
        change = pool.submit(publish, editor, 203)
        wait_for(observer, retry, writer, "cart_owner", repeat)
        wait_for(observer, rival, writer, "cart_owner", conflict)
        wait_for(observer, editor, writer, "product", change)
    finally:
        blocker.rollback()
    assert first.result() == Result("added", 501, 1)
    assert repeat.result() == Result("replay", 501, 1)
    assert conflict.result() == Result("conflict")
    change.result()
    editor.commit()
    assert receipt(observer, "tap") == ((501, 1),)
    assert lines(observer, 203) == [(1, S45, 1)]
    assert add(retry, 7, 1, "tap", 203, 1, FULL, chosen=501) == Result("replay", 501, 1)
    assert add(retry, 7, 1, "tap", 203, 2, NEXT, chosen=501).status == "conflict"
    assert add(retry, 7, 1, "tap", 203, 1, FULL, chosen=501, delta=2).status == "conflict"
    assert add(retry, 7, 1, "new", 203, 2, NEXT, chosen=501) == Result("added", 501, 1)
    assert lines(observer, 203) == [(1, S45, 1), (2, S46, 1)]
    shown = view(observer, 7, 1)
    assert shown == [(203, 1, 501, sorted(FULL), 1, "RESELECT"),
                     (203, 2, 501, sorted(NEXT), 1, "CURRENT")]
    print("CART add first: waits=sku,cart_owner,product tap=added+replay+conflict "
          "sku=501 v1/45=1 RESELECT v2/46=1 CURRENT")


def stock_first(pool, observer, writer, editor):
    editor.begin()
    sql(editor, "UPDATE sku SET stock=0 WHERE tenant=7 AND product_id=204 AND sku_id=501")
    pending = pool.submit(add, writer, 7, 1, "empty", 204, 1, FULL)
    try:
        wait_for(observer, writer, editor, "sku", pending)
    finally:
        editor.commit()
    assert pending.result() == Result("not_sellable")
    assert not lines(observer, 204) and not receipt(observer, "empty")
    print("CART stock first: wait=sku not_sellable lines=0 receipts=0")


def recovery(cfg, observer, writer):
    sql(observer, """CREATE TRIGGER reject_receipt BEFORE INSERT ON cart_add_receipt FOR EACH ROW
                     SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='fixture receipt failure'""")
    try:
        try:
            add(writer, 7, 1, "ack", 205, 1, FULL, delta=2)
        except pymysql.MySQLError as error:
            assert error.args[0] == 1644
        else:
            raise AssertionError("receipt write unexpectedly succeeded")
        assert not lines(observer, 205) and not receipt(observer, "ack")
    finally:
        sql(observer, "DROP TRIGGER reject_receipt")

    # Simulate a lost response after commit; close that connection and ignore its result.
    with closing(pymysql.connect(**cfg)) as lost:
        add(lost, 7, 1, "ack", 205, 1, FULL, delta=2)
    assert add(writer, 7, 1, "more", 205, 1, FULL) == Result("added", 501, 3)
    assert add(writer, 7, 1, "ack", 205, 1, FULL[::-1], delta=2) == Result("replay", 501, 2)
    assert add(writer, 7, 1, "over", 205, 1, FULL, delta=2).status == "not_sellable"
    assert not receipt(observer, "over")
    assert lines(observer, 205) == [(1, S45, 3)]
    assert sql(observer, "SELECT stock FROM sku WHERE tenant=7 AND product_id=205") == ((4,),)
    assert add(writer, 7, 2, "ack", 205, 1, FULL) == Result("added", 501, 1)
    assert add(writer, 8, 1, "ack", 101, 1, [[COLOR, GRAY]]) == Result("added", 501, 1)
    assert add(writer, 8, 2, "ack", 205, 1, FULL) == Result("no_cart")
    assert receipt(observer, "ack") == ((501, 2),)
    assert view(observer, 8, 1) == [(101, 1, 501, [[COLOR, GRAY]], 1, "CURRENT")]
    assert view(observer, 7, 2) == [(205, 1, 501, sorted(FULL), 1, "CURRENT")]
    print("CART receipt failure rolled back both; retry=2 later=3 replay=2 stock=4 "
          "other buyer/tenant independent")


def offer_selection(db):
    sql(db, "INSERT INTO sku VALUES (7,206,502,1,0)")
    for axis, value in FULL:
        sql(db, "INSERT INTO sku_value VALUES (7,206,502,%s,%s)", (axis, value))
    assert add(db, 7, 1, "partial", 206, 1, [[COLOR, WHITE]], chosen=501).status == "no_exact_match"
    assert add(db, 7, 1, "ambiguous", 206, 1, FULL).status == "offer_required"
    assert add(db, 7, 1, "sold", 206, 1, FULL, chosen=502).status == "not_sellable"
    assert not lines(db, 206)
    assert all(not receipt(db, key) for key in ("partial", "ambiguous", "sold"))
    assert add(db, 7, 1, "pick", 206, 1, FULL, chosen=501) == Result("added", 501, 1)
    assert add(db, 7, 1, "pick", 206, 1, FULL, chosen=502).status == "conflict"
    assert add(db, 7, 1, "pick", 206, 1, FULL).status == "conflict"
    assert lines(db, 206) == [(1, S45, 1)]
    assert add(db, 7, 1, "default", 103, 1, []) == Result("added", 701, 1)
    print("CART partial blocked; offer required even with one in stock; explicit=501 default=701")


def exercise_cart(cfg):
    cfg = dict(cfg, database="sku_selection")
    with ExitStack() as stack:
        def connect():
            db = stack.enter_context(closing(pymysql.connect(**cfg)))
            sql(db, "SET SESSION innodb_lock_wait_timeout=12")
            return db

        observer, writer, retry, editor, blocker, rival = [connect() for _ in range(6)]
        install(observer)
        stale_snapshot(writer, editor)
        with ThreadPoolExecutor(max_workers=4) as pool:
            publisher_first(pool, observer, writer, editor)
            add_first(pool, observer, writer, retry, editor, blocker, rival)
            stock_first(pool, observer, writer, editor)
        recovery(cfg, observer, writer)
        offer_selection(observer)
