"""Reproduce silent order loss and exercise the checked SQLite upgrade."""
from contextlib import closing
from dataclasses import replace
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from order_manifest import Approval, OrderMismatch, checked_upgrade
from verify import GUARDS, ORDER_GUARD, TABLES, install_guard, queue
from verify_changes import refunded, seed, unpaid, view
from verify_replace import connect, reject, snapshot, sync_paid

MERCHANT = "demo-shop"
CUTOFF = "batch-42"
HEADER = ["orders-v1", MERCHANT, CUTOFF]
# Synthetic upstream facts, never built by selecting from the database under test.
ROWS = [
    ["one", "tx-one", "CNY", 1990, "PENDING", 3],
    ["other", "tx-other", "CNY", 1990, "PENDING", 3],
    ["full", "tx-full", "CNY", 1990, "PAID", 0],
    ["001", "tx-001", "CNY", 1990, "PENDING", 3],
    ["1", "tx-1", "CNY", 1990, "PENDING", 3],
]
OVERWRITE = """INSERT OR REPLACE INTO orders VALUES
               ('extra','tx-other','CNY',1990,'PENDING',3)"""


def fixture(path, rows=ROWS, header=HEADER):
    raw = "".join(json.dumps(row) + "\n" for row in [header, *rows]).encode()
    path.write_bytes(raw)
    return Approval(MERCHANT, CUTOFF, len(rows), hashlib.sha256(raw).hexdigest())


def upgrade(conn, path, approval):
    return checked_upgrade(conn, path, approval, merchant=MERCHANT, cutoff=CUTOFF)


def refused(exc_type, action, message=None):
    try:
        action()
    except exc_type as error:
        if message:
            assert str(error) == message, str(error)
        return error
    raise AssertionError("expected " + (message or exc_type.__name__))


def guards(conn):
    return dict(conn.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger'"))


def verify_inputs(conn, root):
    before = snapshot(conn), guards(conn)
    path = root / "candidate.jsonl"
    good = fixture(path)
    conn.execute("BEGIN")
    refused(ValueError, lambda: upgrade(conn, path, good),
            "need idle connection with isolation_level=None")
    assert conn.in_transaction
    conn.rollback()
    conn.execute("PRAGMA foreign_keys=OFF")
    refused(ValueError, lambda: upgrade(conn, path, good), "enable foreign keys first")
    conn.execute("PRAGMA foreign_keys=ON")
    for control, message in [
        (replace(good, merchant="different-shop"), "wrong scope"),
        (replace(good, cutoff="batch-41"), "wrong scope"),
        (replace(good, count=6), "incomplete export"),
    ]:
        refused(ValueError, lambda: upgrade(conn, path, control), message)
    fixture(path, list(reversed(ROWS)))  # Valid records, different bytes from the approved export.
    refused(ValueError, lambda: upgrade(conn, path, good), "export changed")
    path.write_bytes(path.read_bytes()[:-30])
    refused(ValueError, lambda: upgrade(conn, path, good), "export changed")
    wrong = fixture(path, header=["orders-v1", MERCHANT, "batch-41"])
    refused(ValueError, lambda: upgrade(conn, path, wrong), "wrong header")
    for field, replacement in [(0, "1"), (1, "tx-1"), (3, "1990"), (5, True)]:
        rows = [row.copy() for row in ROWS]
        rows[0][field] = replacement
        control = fixture(path, rows)
        refused(sqlite3.IntegrityError if field < 2 else ValueError,
                lambda: upgrade(conn, path, control))
        assert not conn.in_transaction
    assert before == (snapshot(conn), guards(conn))
    print("CHECK scope/header/count/reordered/truncation=blocked duplicates=blocked weakTypes=blocked")


def verify_coverage(conn, root):
    candidate = root / "alternative.jsonl"
    swapped = [row.copy() for row in ROWS]
    swapped[3][1], swapped[4][1] = swapped[4][1], swapped[3][1]
    for rows, expected in [
        (ROWS[:-1], {"extra": ["1"]}),
        (ROWS + [["late", "tx-late", "CNY", 1990, "PENDING", 3]], {"missing": ["late"]}),
        (swapped, {"changed": ["001", "1"]}),
    ]:
        approval = fixture(candidate, rows)
        error = refused(OrderMismatch, lambda: upgrade(conn, candidate, approval))
        assert error.examples == expected, error.examples
    print("CHECK localOnly=1 sourceOnly=late swappedTrades=001/1")


def verify_fields(conn, path, approval):
    for column, wrong, right in [
        ("trade", "tx-moved", "tx-001"), ("currency", "USD", "CNY"),
        ("amount_minor", 1991, 1990), ("state", "PAID", "PENDING"), ("reserved", 0, 3)
    ]:
        sql = f"UPDATE orders SET {column}=? WHERE id='001'"
        conn.execute(sql, (wrong,))
        error = refused(OrderMismatch, lambda: upgrade(conn, path, approval))
        assert error.counts == {"changed": 1} and error.examples["changed"] == ["001"], column
        assert not conn.in_transaction
        conn.execute(sql, (right,))
    print("CHECK changed=trade,currency,amount_minor,state,reserved distinct=001/1")


def verify_sweep(conn, path, approval):
    before = snapshot(conn), guards(conn)
    conn.execute("""CREATE TRIGGER skip_review BEFORE UPDATE ON reconciliation
                    WHEN OLD.order_id='full' BEGIN SELECT RAISE(IGNORE); END""")
    refused(ValueError, lambda: upgrade(conn, path, approval), "incomplete review sweep")
    conn.execute("DROP TRIGGER skip_review")
    assert before == (snapshot(conn), guards(conn))
    conn.execute("""CREATE TRIGGER change_reservation AFTER UPDATE ON reconciliation
                    BEGIN UPDATE orders SET reserved=0 WHERE id='other'; END""")
    error = refused(OrderMismatch, lambda: upgrade(conn, path, approval))
    assert error.examples == {"changed": ["other"]}
    conn.execute("DROP TRIGGER change_reservation")
    assert before == (snapshot(conn), guards(conn))
    print("CHECK skipReview=rollback reservationChange=rollback")


def verify_loss(db, path, approval):
    with closing(connect(db)) as old, closing(connect(db)) as check:
        check.execute("PRAGMA busy_timeout=0")
        old.execute("BEGIN IMMEDIATE")
        old.execute(OVERWRITE)
        busy = refused(sqlite3.OperationalError, lambda: upgrade(check, path, approval))
        assert busy.sqlite_errorcode == sqlite3.SQLITE_BUSY
        assert old.in_transaction and not check.in_transaction
        old.commit()
        # The earlier complete set is now stale, even though the totals match.
        assert check.execute("PRAGMA foreign_key_check").fetchall() == []
        assert check.execute("SELECT COUNT(*),SUM(amount_minor) FROM orders").fetchone() == (5, 9950)
        before = snapshot(old), guards(old)
        error = refused(OrderMismatch, lambda: upgrade(check, path, approval))
        assert error.counts == {"missing": 1, "extra": 1}, error.counts
        assert error.examples == {"missing": ["other"], "extra": ["extra"]}
        assert before == (snapshot(old), guards(old))
        print("CHECK busy=retry orders=5 cents=9950 fkErrors=0 missing=other extra=extra upgrade=blocked")
        # Negative control on the damaged copy only.
        assert install_guard(db) == 2
        assert view(old, "other") is None
        refused(OrderMismatch, lambda: upgrade(check, path, approval))
        print("CHECK unchecked=2 stillMissing=other recheck=blocked")


def exit_before_commit(db, path, approval):
    with closing(connect(db)) as conn:
        def stop(sql):
            if sql.strip() == "COMMIT":
                os._exit(73)
        conn.set_trace_callback(stop)
        upgrade(conn, path, approval)
        raise AssertionError("commit hook not reached")


def verify_recovery(db, path, approval):
    child = multiprocessing.get_context("spawn").Process(
        target=exit_before_commit, args=(db, path, approval))
    child.start()
    child.join(10)
    if child.is_alive():
        child.kill()
        child.join()
        raise AssertionError("upgrade timed out")
    assert child.exitcode == 73

    with closing(connect(db)) as check, closing(connect(db)) as writer:
        assert guards(writer) == {"review_changed_order": ORDER_GUARD}
        assert view(writer, "one")[1] == "CHECK_UNPAID_CLOSE"
        assert view(writer, "full")[1] == "CHECK_FULL_REFUND"
        assert writer.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        orders, _ = snapshot(writer)
        writer.execute("PRAGMA busy_timeout=0")
        attempts = []

        def competing_import(sql):
            if sql.strip().startswith("SELECT 'missing'"):
                try:
                    writer.execute(OVERWRITE)
                except sqlite3.OperationalError as exc:
                    attempts.append(exc.sqlite_errorcode)

        check.set_trace_callback(competing_import)
        assert upgrade(check, path, approval) == 2
        check.set_trace_callback(None)
        assert attempts == [sqlite3.SQLITE_BUSY] * 2, "unprotected comparison"
        assert guards(writer) == GUARDS
        assert snapshot(writer) == (orders, [("full", "CONFLICT"), ("one", "CONFLICT")])
        reject(lambda: writer.execute(OVERWRITE), "order or trade already exists")
        assert queue(db, unpaid("001")) == "CHECK_UNPAID_CLOSE"
        assert upgrade(check, path, approval) == 0
        assert view(writer, "001")[1] == "CHECK_UNPAID_CLOSE"
        print("CHECK exit=73 recovered=old duringCompare=BUSY upgraded=2 repeat=0 freshReview=kept")

        assert sync_paid(writer, "1", "tx-1", "CNY", 1990) == "applied"
        error = refused(OrderMismatch, lambda: upgrade(check, path, approval))
        assert error.examples == {"changed": ["1"]}
        assert view(writer, "1") == ("PAID", None, 3)
        print("CHECK laterPayment=preserved previousExport=stale order=1")


def run(root):
    db, backup, path = root / "old.db", root / "before-import.db", root / "approved.jsonl"
    approval = fixture(path)
    with closing(connect(db)) as old, closing(connect(backup)) as target:
        old.executescript(TABLES + ORDER_GUARD + ";")
        seed(old, {"one": False, "other": False, "full": True, "001": False, "1": False})
        assert queue(db, unpaid("one")) == "CHECK_UNPAID_CLOSE"
        assert queue(db, refunded("full")) == "CHECK_FULL_REFUND"
        old.backup(target)
        verify_inputs(old, root)
        verify_coverage(old, root)
        verify_fields(old, path, approval)
        verify_sweep(old, path, approval)
    verify_loss(db, path, approval)
    # Only the separate, verified pre-import copy is eligible. Never overwrite the damaged file.
    verify_recovery(backup, path, approval)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O.")
    with TemporaryDirectory(prefix="order-manifest-") as tmp:
        run(Path(tmp))
    print(f"PASS SQLite {sqlite3.sqlite_version} order manifest")
