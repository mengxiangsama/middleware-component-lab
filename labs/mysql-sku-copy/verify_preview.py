"""Verify reviewed SKU copies on private InnoDB connections with real lock waits."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, ExitStack
from pathlib import Path
import signal
import sys
import time

import pymysql

from preview import confirm, preview
from verify import execute as sql, interrupt, main, tx
from verify_copy import A, B, HERE, apply, expect_error

IDS = [str(A), str(B)]
CODE = b"sample-001"
PRICE = "UPDATE sku SET mall_cent=%s WHERE tenant_id=%s AND sku_id=%s"


def install(db, filename):
    for statement in (HERE / filename).read_text().split(";"):
        if statement.strip():
            sql(db, statement)


def add(db, tenant, sku, spu, cents):
    sql(db, "INSERT INTO sku VALUES (%s,%s,%s,%s,%s,1000,2)", (tenant, sku, spu, CODE, cents))


def targets(db, tenant):
    return sql(db, """SELECT sku_id,spu_id,barcode,mall_cent,gift_cent,offer_type
                      FROM sku WHERE tenant_id=%s AND sku_id IN (%s,%s) ORDER BY sku_id""",
               (tenant, A+10, B+10))


def status(db, tenant, op):
    rows = sql(db, "SELECT state FROM copy_receipt WHERE tenant_id=%s AND operation_id=%s",
               (tenant, op))
    return rows[0][0] if rows else None


def wait_for(observer, waiter, blocker, table, future):
    deadline = time.monotonic() + 4
    # Resolve both transaction owners. The blocking thread column alone did not
    # identify the inserting connection in the duplicate-key wait on this fixture.
    while not sql(observer, """
        SELECT 1 FROM performance_schema.data_lock_waits w
        JOIN information_schema.innodb_trx r ON r.trx_id=w.REQUESTING_ENGINE_TRANSACTION_ID
        JOIN information_schema.innodb_trx b ON b.trx_id=w.BLOCKING_ENGINE_TRANSACTION_ID
        JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
        WHERE r.trx_mysql_thread_id=%s AND b.trx_mysql_thread_id=%s AND l.OBJECT_NAME=%s
    """, (waiter.thread_id(), blocker.thread_id(), table)):
        if future.done() or time.monotonic() > deadline:
            raise AssertionError(f"no observed wait on {table}")
        # Leave INNODB_TRX enough time between reads to refresh its snapshot.
        time.sleep(.16)


def pending(db, tenant, op):
    state, doc = preview(db, tenant, op, IDS)
    assert state == "PENDING"
    return doc["preview_id"]


def edit_wins(db, observer, editor, pool):
    state, doc = preview(db, 1, b"price", IDS[::-1])
    assert state == "PENDING" and [r["from"] for r in doc["items"]] == IDS
    assert [r["to"] for r in doc["items"]] == [str(A+10), str(B+10)]
    assert [r["mall_cent"] for r in doc["items"]] == [7500, 9200]
    assert [r["spu"] for r in doc["items"]] == ["101", "102"]
    assert {r["revision"] for r in doc["items"]} == {"1"}
    token = doc["preview_id"]
    assert preview(db, 1, b"price", IDS) == (state, doc)
    assert preview(db, 1, b"price", IDS[:1]) == ("CONFLICT", None)
    assert apply(db, 1, b"price", IDS) == "CONFLICT"
    assert confirm(db, 1, b"price", "wrong") == "CONFLICT"
    assert confirm(db, 2, b"price", token) == "MISSING"
    assert not targets(observer, 1)
    with tx(editor):
        sql(editor, PRICE, (8900, 1, B))
        future = pool.submit(confirm, db, 1, b"price", token)
        wait_for(observer, db, editor, "sku", future)
        assert status(observer, 1, b"price") == "PENDING" and not targets(observer, 1)
    assert future.result(timeout=5) == "STALE"
    assert preview(db, 1, b"price", IDS) == ("STALE", doc)
    assert confirm(db, 1, b"price", token) == "STALE"
    assert not targets(observer, 1)
    print("PASS edit first: observed source lock wait, 9200 -> 8900, STALE, targets=0; preview unchanged")


def reverted_edits(db, observer):
    for op in (b"price-back", b"recreated", b"barcode", b"missing"):
        token = pending(db, 2, op)
        if op == b"price-back":
            sql(db, PRICE, (8900, 2, B))
            sql(db, PRICE, (9200, 2, B))
        elif op == b"barcode":
            sql(db, "UPDATE sku SET barcode=%s WHERE tenant_id=2 AND sku_id=%s", (b"new", B))
        else:
            sql(db, "DELETE FROM sku WHERE tenant_id=2 AND sku_id=%s", (B,))
            if op == b"recreated":
                add(db, 2, B, 102, 9200)
        assert confirm(db, 2, op, token) == "STALE"
        assert status(observer, 2, op) == "STALE" and not targets(observer, 2)
    expect_error(lambda: preview(db, 2, b"no-source", IDS), ValueError, lambda e: "missing" in str(e))
    assert status(observer, 2, b"no-source") is None
    print("PASS revised sources: price changed back, identical delete/reinsert, new barcode and deletion blocked")


def confirm_wins(db, observer, editor, other, blocker, pool):
    op = b"reviewed"
    token = pending(db, 1, op)
    # Existing target on the second item. A tentative first insert and its trigger roll back.
    add(blocker, 1, B+10, 999, 123)
    expect_error(lambda: confirm(db, 1, op, token), pymysql.err.IntegrityError,
                 lambda e: e.args[0] == 1062)
    assert targets(observer, 1) == ((B+10, 999, CODE, 123, 1000, 2),)
    assert not sql(observer, "SELECT 1 FROM sku_revision WHERE tenant_id=1 AND sku_id=%s", (A+10,))
    assert status(observer, 1, op) == "PENDING"
    sql(blocker, "DELETE FROM sku WHERE tenant_id=1 AND sku_id=%s", (B+10,))
    print("PASS last destination occupied: 1062, first target and revision rolled back, still PENDING")

    # Stop the first confirmation after its first insert using an uncommitted second target.
    blocker.begin()
    try:
        add(blocker, 1, B+10, 999, 456)
        first = pool.submit(confirm, db, 1, op, token)
        wait_for(observer, db, blocker, "sku", first)
        duplicate = pool.submit(confirm, other, 1, op, token)
        wait_for(observer, other, db, "copy_receipt", duplicate)
        edit = pool.submit(sql, editor, PRICE, (9700, 1, B))
        wait_for(observer, editor, db, "sku", edit)
        assert not targets(observer, 1) and status(observer, 1, op) == "PENDING"
    finally:
        blocker.rollback()
    assert first.result(timeout=5) == "COPIED"
    assert duplicate.result(timeout=5) == "REPLAY"
    edit.result(timeout=5)
    assert sql(observer, "SELECT mall_cent FROM sku WHERE tenant_id=1 AND sku_id=%s", (B,)) == ((9700,),)
    assert targets(observer, 1) == (
        (A+10, None, CODE, 7500, 7500, 1), (B+10, None, CODE, 8900, 8900, 1))
    assert status(observer, 1, op) == "COPIED"
    assert confirm(db, 1, op, token) == "REPLAY"
    assert confirm(db, 1, op, "wrong") == "CONFLICT"
    assert apply(db, 1, op, IDS) == "CONFLICT"
    print("PASS confirm first: target, receipt and price waits observed; COPIED + REPLAY; targets=7500/8900, source=9700")


def lock_timeout(db, observer, blocker, pool):
    token = pending(db, 5, b"price")
    # An active caller transaction must not be implicitly committed by BEGIN.
    db.begin()
    try:
        sql(db, PRICE, (1200, 5, A))
        expect_error(lambda: confirm(db, 5, b"price", token), RuntimeError, lambda e: "idle" in str(e))
    finally:
        db.rollback()
    sql(db, "SET SESSION innodb_lock_wait_timeout=1")
    blocker.begin()
    try:
        add(blocker, 5, B+10, 999, 456)
        pending_copy = pool.submit(confirm, db, 5, b"price", token)
        wait_for(observer, db, blocker, "sku", pending_copy)
        expect_error(lambda: pending_copy.result(timeout=4), pymysql.err.OperationalError,
                     lambda e: e.args[0] == 1205)
        assert status(observer, 5, b"price") == "PENDING" and not targets(observer, 5)
        assert not sql(observer, "SELECT 1 FROM sku_revision WHERE tenant_id=5 AND sku_id=%s", (A+10,))
    finally:
        blocker.rollback()
        sql(db, "SET SESSION innodb_lock_wait_timeout=7")
    assert confirm(db, 5, b"price", token) == "COPIED"
    assert [row[3] for row in targets(observer, 5)] == [7500, 9200]
    assert status(observer, 1, b"price") == "STALE"
    print("PASS lock timeout: 1205 left no targets, same preview retried after release, tenant 1 still STALE")


def lost_reply(db, observer, cfg):
    op = b"lost"
    token = pending(db, 3, op)
    with closing(pymysql.connect(**cfg)) as writer:
        commit = writer.commit

        def stop():
            commit()
            raise InterruptedError("application lost the success response")

        writer.commit = stop
        expect_error(lambda: confirm(writer, 3, op, token), InterruptedError, lambda e: True)
    assert status(observer, 3, op) == "COPIED"
    original = targets(observer, 3)
    assert len(original) == 2 and original[1][3:5] == (9200, 9200)
    sql(db, "DELETE FROM sku WHERE tenant_id=3 AND sku_id=%s", (B,))
    with closing(pymysql.connect(**cfg)) as retry:
        assert confirm(retry, 3, op, token) == "REPLAY"
        state, doc = preview(retry, 3, op, IDS)
        assert state == "COPIED" and doc["preview_id"] == token
    assert targets(observer, 3) == original
    print("PASS post-commit interruption: source deleted, fresh connection replayed original two targets")


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE reviewed_copy")
        sql(admin, "USE reviewed_copy")
        install(admin, "schema.sql")
        for tenant in (1, 2, 3, 4, 5):
            add(admin, tenant, A, 101, 7500)
            add(admin, tenant, B, 102, 9200)
        # The original contract accepts the price at execution time.
        assert sql(admin, "SELECT mall_cent FROM sku WHERE tenant_id=4 AND sku_id=%s", (B,)) == ((9200,),)
        sql(admin, PRICE, (8900, 4, B))
        assert apply(admin, 4, b"price", IDS) == "COPIED"
        assert targets(admin, 4)[1][3:5] == (8900, 8900)
        install(admin, "preview.sql")
        assert status(admin, 4, b"price") == "COPIED"
        assert apply(admin, 4, b"price", IDS[::-1]) == "REPLAY"
        assert preview(admin, 4, b"price", IDS) == ("CONFLICT", None)
        print("PASS original rule: saw 9200, copied 8900; legacy receipt still replays and cannot become a preview")

    cfg = dict(cfg, database="reviewed_copy")
    with ExitStack() as stack:
        db, observer, editor, other, blocker = [
            stack.enter_context(closing(pymysql.connect(**cfg))) for _ in range(5)]
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=3))
        for conn in (db, editor, other, blocker):
            sql(conn, "SET SESSION innodb_lock_wait_timeout=7")
        edit_wins(db, observer, editor, pool)
        reverted_edits(db, observer)
        confirm_wins(db, observer, editor, other, blocker, pool)
        lock_timeout(db, observer, blocker, pool)
        lost_reply(db, observer, cfg)
        assert not targets(observer, 2) and len(targets(observer, 4)) == 2


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
