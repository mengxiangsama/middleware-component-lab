#!/usr/bin/env python3
"""Run a local reconciliation-queue experiment with synthetic normalized facts."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier

# Keep the original two tables usable for the upgrade test.
TABLES = """
PRAGMA foreign_keys = ON;
CREATE TABLE orders (
    id TEXT PRIMARY KEY,
    trade TEXT UNIQUE NOT NULL,
    currency TEXT NOT NULL,
    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
    state TEXT NOT NULL,
    reserved INTEGER NOT NULL
) STRICT;
CREATE TABLE reconciliation (
    order_id TEXT PRIMARY KEY REFERENCES orders(id),
    route TEXT NOT NULL CHECK (route IN (
        'NEED_EVIDENCE','CHECK_UNPAID_CLOSE','CHECK_FULL_REFUND','CONFLICT'
    ))
) STRICT;
"""


# Only these four fields contribute to a strong route. A change in the
# order must invalidate it even if no other provider notification arrives.
ORDER_GUARD = """
CREATE TRIGGER review_changed_order
AFTER UPDATE ON orders
WHEN OLD.trade IS NOT NEW.trade
  OR OLD.currency IS NOT NEW.currency
  OR OLD.amount_minor IS NOT NEW.amount_minor
  OR OLD.state IS NOT NEW.state
BEGIN
    UPDATE reconciliation SET route='CONFLICT'
     WHERE order_id=NEW.id AND route IN ('CHECK_UNPAID_CLOSE','CHECK_FULL_REFUND');
END
""".strip()
# Sync contract: create with a fresh id and trade, amend with UPDATE.
# REPLACE can remove rows via either unique key, bypassing the UPDATE above.
# The importer writes only named business columns, never SQLite rowids.
GUARDS = {
    "review_changed_order": ORDER_GUARD,
    "require_new_order": """
CREATE TRIGGER require_new_order
BEFORE INSERT ON orders
WHEN EXISTS (SELECT 1 FROM orders WHERE id=NEW.id OR trade=NEW.trade)
BEGIN
    SELECT RAISE(ABORT, 'order or trade already exists');
END
""".strip(),
    "preserve_order_identity": """
CREATE TRIGGER preserve_order_identity
BEFORE UPDATE ON orders
WHEN OLD.id IS NOT NEW.id
  OR EXISTS (SELECT 1 FROM orders WHERE trade=NEW.trade AND id<>OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'order identity conflict');
END
""".strip(),
    "retain_order": """
CREATE TRIGGER retain_order
BEFORE DELETE ON orders
BEGIN
    SELECT RAISE(ABORT, 'retain order for reconciliation');
END
""".strip(),
}
SCHEMA = TABLES + "".join(sql + ";\n" for sql in GUARDS.values())


def install_guard(db):
    """Upgrade either previous lab schema. Do not preinstall guards manually."""
    with closing(sqlite3.connect(db, isolation_level=None)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        return install_guard_in_transaction(conn)


def install_guard_in_transaction(conn):
    """Caller holds BEGIN IMMEDIATE through verification, DDL and route invalidation."""
    if not conn.in_transaction:
        raise ValueError("upgrade requires a write transaction")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("orphaned reconciliation")
    installed = dict(conn.execute("""
        SELECT name, sql FROM sqlite_schema WHERE type='trigger'
    """))
    missing = []
    for name, sql in GUARDS.items():
        if name not in installed:
            missing.append(sql)
        elif installed[name] != sql:
            raise ValueError("unexpected order guard definition")
    if not missing:
        return 0

    # Even the UPDATE-only schema allowed a same-id replacement.
    # No evidence snapshot remains to distinguish its old routes.
    for sql in missing:
        conn.execute(sql)
    changed = conn.execute("""
        UPDATE reconciliation SET route='CONFLICT'
         WHERE route IN ('CHECK_UNPAID_CLOSE','CHECK_FULL_REFUND')
    """).rowcount
    if conn.execute("""
        SELECT 1 FROM reconciliation
         WHERE route IN ('CHECK_UNPAID_CLOSE','CHECK_FULL_REFUND') LIMIT 1
    """).fetchone() is not None:
        raise ValueError("incomplete review sweep")
    return changed


@dataclass(frozen=True)
class Fact:
    """Fixture produced by a trusted adapter, NOT raw provider input."""

    order_id: str
    trade: str
    kind: str = "UNKNOWN"  # TRADE_CLOSED alone yields UNKNOWN.
    currency: str | None = None
    amount_minor: int | None = None


def classify(fact, trade, currency, amount_minor, state):
    if fact.trade != trade:
        # Never attach a different transaction to this order.
        raise ValueError("transaction identity mismatch")
    # UNKNOWN concerns the reason for closure. Independently verified
    # original-order fields may already contradict the local record.
    if fact.currency is not None and fact.currency != currency:
        return "CONFLICT"
    if fact.amount_minor is not None and (
            type(fact.amount_minor) is not int or fact.amount_minor != amount_minor):
        return "CONFLICT"
    if fact.kind == "UNKNOWN":
        return "NEED_EVIDENCE"
    if fact.currency is None or fact.amount_minor is None:
        return "CONFLICT"
    if fact.kind == "EXPIRED_UNPAID" and state == "PENDING":
        return "CHECK_UNPAID_CLOSE"
    if fact.kind == "FULLY_REFUNDED" and state == "PAID":
        return "CHECK_FULL_REFUND"
    return "CONFLICT"


def queue(db, fact, *, force_rollback=False, timeout=5):
    """Only enqueue a review classification; the worker is not in this example."""
    with closing(sqlite3.connect(db, isolation_level=None, timeout=timeout)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT trade, currency, amount_minor, state FROM orders WHERE id=?",
                (fact.order_id,),
            ).fetchone()
            if row is None:
                raise ValueError("unknown order")
            route = classify(fact, *row)
            # Sticky manual review for strong contradictions. Weak evidence can
            # neither downgrade nor contradict already established routing.
            result = conn.execute("""
                INSERT INTO reconciliation VALUES (?, ?)
                ON CONFLICT(order_id) DO UPDATE SET route = CASE
                    WHEN reconciliation.route = 'CONFLICT' THEN 'CONFLICT'
                    WHEN excluded.route = 'NEED_EVIDENCE' THEN reconciliation.route
                    WHEN reconciliation.route IN ('NEED_EVIDENCE', excluded.route)
                        THEN excluded.route
                    ELSE 'CONFLICT'
                END
                RETURNING route
            """, (fact.order_id, route)).fetchone()[0]
            if force_rollback:
                conn.rollback()
            else:
                conn.commit()
            return None if force_rollback else result
        except BaseException:
            conn.rollback()
            raise


def verify(db):
    orders = [
        ("unpaid", "tx-u", "CNY", 1990, "PENDING", 3),
        ("refunded", "tx-r", "CNY", 1990, "PAID", 0),
        ("unknown", "tx-n", "CNY", 1990, "PENDING", 3),
        ("diff-amount", "tx-m", "CNY", 1990, "PAID", 0),
        ("diff-currency", "tx-c", "CNY", 1990, "PAID", 0),
        ("race", "tx-p", "CNY", 1990, "PAID", 0),
        ("rollback", "tx-v", "CNY", 1990, "PAID", 0),
    ]
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript(SCHEMA)
        with conn:
            conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?)", orders)

    def full(order, trade):
        return Fact(order, trade, "FULLY_REFUNDED", "CNY", 1990)

    assert queue(db, Fact("unknown", "tx-n")) == "NEED_EVIDENCE"
    assert queue(db, Fact("refunded", "tx-r")) == "NEED_EVIDENCE"
    assert queue(db, full("refunded", "tx-r")) == "CHECK_FULL_REFUND"
    assert queue(db, full("refunded", "tx-r")) == "CHECK_FULL_REFUND"
    assert queue(db, Fact("refunded", "tx-r")) == "CHECK_FULL_REFUND"
    assert queue(db, Fact("unpaid", "tx-u", "EXPIRED_UNPAID", "CNY", 1990)) == "CHECK_UNPAID_CLOSE"
    assert queue(db, replace(full("diff-amount", "tx-m"), amount_minor=1989)) == "CONFLICT"
    assert queue(db, full("diff-amount", "tx-m")) == "CONFLICT"
    assert queue(db, replace(full("diff-currency", "tx-c"), currency="USD")) == "CONFLICT"

    try:
        queue(db, full("unknown", "tx-r"))
    except ValueError as error:
        assert str(error) == "transaction identity mismatch"
    else:
        raise AssertionError("accepted another trade's evidence")

    barrier = Barrier(2, timeout=5)

    def compete():
        barrier.wait()
        return queue(db, full("race", "tx-p"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(compete), pool.submit(compete)
        assert a.result(timeout=10) == b.result(timeout=10) == "CHECK_FULL_REFUND"

    # Contrary strong evidence goes to manual review, not to unpaid close.
    assert queue(db, Fact("race", "tx-p", "EXPIRED_UNPAID", "CNY", 1990)) == "CONFLICT"
    assert queue(db, full("race", "tx-p")) == "CONFLICT"

    assert queue(db, full("rollback", "tx-v"), force_rollback=True) is None
    with closing(sqlite3.connect(db)) as observer:
        assert observer.execute(
            "SELECT route FROM reconciliation WHERE order_id=?", ("rollback",)
        ).fetchone() is None
    assert queue(db, full("rollback", "tx-v")) == "CHECK_FULL_REFUND"

    with closing(sqlite3.connect(db)) as observer:
        assert observer.execute("SELECT * FROM orders ORDER BY id").fetchall() == sorted(orders)
        assert dict(observer.execute("SELECT order_id, route FROM reconciliation")) == {
            "unpaid": "CHECK_UNPAID_CLOSE", "refunded": "CHECK_FULL_REFUND",
            "unknown": "NEED_EVIDENCE", "diff-amount": "CONFLICT",
            "diff-currency": "CONFLICT", "race": "CONFLICT",
            "rollback": "CHECK_FULL_REFUND",
        }
    print(f"SQLite {sqlite3.sqlite_version}: unpaid=review-close, full=review-refund, "
          "status-only=need-evidence, conflicts=review, concurrent replay=one row, "
          "rollback=no row/retry=one, orders and reservations unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O so that checks execute")
    with TemporaryDirectory(prefix="closed-reconcile-") as folder:
        verify(Path(folder) / "lab.sqlite")
