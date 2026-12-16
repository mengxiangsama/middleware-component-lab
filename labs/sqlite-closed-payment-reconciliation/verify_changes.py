"""Check local payment reconciliation against real SQLite order updates."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import Fact, SCHEMA, TABLES, install_guard, queue


def unpaid(key):
    return Fact(key, "tx-" + key, "EXPIRED_UNPAID", "CNY", 1990)


def refunded(key):
    return Fact(key, "tx-" + key, "FULLY_REFUNDED", "CNY", 1990)


def seed(conn, keys):
    conn.executemany(
        "INSERT INTO orders VALUES (?, ?, 'CNY', 1990, ?, ?)",
        [(key, "tx-" + key, "PAID" if paid else "PENDING", 0 if paid else 3)
         for key, paid in keys.items()],
    )


def view(conn, key):
    return conn.execute("""
        SELECT state, route, reserved FROM orders
        LEFT JOIN reconciliation ON order_id=id WHERE id=?
    """, (key,)).fetchone()


def verify_changes(db):
    before = ("PENDING", "CHECK_UNPAID_CLOSE", 3)
    after = ("PAID", "CONFLICT", 3)
    with closing(sqlite3.connect(db, isolation_level=None)) as orders, \
            closing(sqlite3.connect(db, isolation_level=None)) as reader:
        assert orders.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        orders.executescript(SCHEMA)
        seed(orders, {"late": False, "first": False, "bind": False,
                      "amount": True, "currency": True, "steady": False,
                      "weak": False, "empty": False})
        for key in ("late", "bind", "steady"):
            assert queue(db, unpaid(key)) == "CHECK_UNPAID_CLOSE"
        for key in ("amount", "currency"):
            assert queue(db, refunded(key)) == "CHECK_FULL_REFUND"
        assert queue(db, Fact("weak", "tx-weak")) == "NEED_EVIDENCE"

        # Queue first. A separate business connection records a late payment.
        pay = "UPDATE orders SET state='PAID' WHERE id='late'"
        orders.execute("BEGIN IMMEDIATE")
        orders.execute(pay)
        assert view(orders, "late") == after and view(reader, "late") == before
        orders.rollback()
        assert view(reader, "late") == before

        # If the review write itself fails, the order statement must fail too.
        orders.execute("""
            CREATE TRIGGER block_review BEFORE UPDATE ON reconciliation
            WHEN NEW.order_id='late'
            BEGIN SELECT RAISE(ABORT, 'review unavailable'); END
        """)
        try:
            orders.execute(pay)
        except sqlite3.IntegrityError as exc:
            assert str(exc) == "review unavailable"
        else:
            raise AssertionError("payment committed with a stale review")
        assert view(reader, "late") == before
        orders.execute("DROP TRIGGER block_review")

        reader.execute("BEGIN")
        assert view(reader, "late") == before
        orders.execute(pay)  # autocommit
        assert view(reader, "late") == before  # still in the old WAL snapshot
        reader.commit()
        assert view(reader, "late") == after  # no second notification needed
        assert queue(db, Fact("late", "tx-late")) == "CONFLICT"
        assert queue(db, refunded("late")) == "CONFLICT"
        print("late: rollback+abort=PENDING/close old_snapshot=PENDING/close "
              "fresh=PAID/conflict replay=conflict reserved=3")

        # Payment writer first. Force a real lock conflict without sleeps.
        orders.execute("BEGIN IMMEDIATE")
        orders.execute("UPDATE orders SET state='PAID' WHERE id='first'")
        try:
            queue(db, unpaid("first"), timeout=0)
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
        else:
            raise AssertionError("queue unexpectedly acquired the writer lock")
        assert view(reader, "first") == ("PENDING", None, 3)
        orders.commit()
        assert view(reader, "first") == ("PAID", None, 3)
        assert queue(db, unpaid("first")) == "CONFLICT"
        assert view(reader, "first") == after
        print("writer first: SQLITE_BUSY no row; retry=PAID/conflict")

        orders.execute("UPDATE orders SET trade='new' WHERE id='bind'")
        assert view(reader, "bind") == ("PENDING", "CONFLICT", 3)
        assert queue(db, Fact("bind", "new")) == "CONFLICT"
        try:
            queue(db, unpaid("bind"))
        except ValueError as exc:
            assert str(exc) == "transaction identity mismatch"
        else:
            raise AssertionError("old trade was accepted")
        orders.execute("UPDATE orders SET trade='tx-bind' WHERE id='bind'")
        assert queue(db, unpaid("bind")) == "CONFLICT"
        orders.execute("UPDATE orders SET amount_minor=1991 WHERE id='amount'")
        orders.execute("UPDATE orders SET currency='USD' WHERE id='currency'")
        for key in ("amount", "currency"):
            assert view(reader, key) == ("PAID", "CONFLICT", 0)
        orders.execute("UPDATE orders SET state=state, reserved=2 WHERE id='steady'")
        assert view(reader, "steady") == ("PENDING", "CHECK_UNPAID_CLOSE", 2)
        orders.execute("UPDATE orders SET state='PAID' WHERE id IN ('weak','empty')")
        assert view(reader, "weak") == ("PAID", "NEED_EVIDENCE", 3)
        assert view(reader, "empty") == ("PAID", None, 3)
        assert reader.execute("SELECT count(*) FROM reconciliation").fetchone() == (7,)
        assert reader.execute("PRAGMA foreign_key_check").fetchall() == []
        print("trade/amount/currency=conflict old_trade=rejected restored_link=conflict "
              "steady=close weak=need_evidence empty=none rows=7")


def verify_upgrade(db):
    with closing(sqlite3.connect(db, isolation_level=None)) as conn:
        conn.executescript(TABLES)
        seed(conn, {"old": False, "rebound": False, "full": True,
                    "weak": False, "new": False})
        assert queue(db, unpaid("old")) == "CHECK_UNPAID_CLOSE"
        assert queue(db, refunded("full")) == "CHECK_FULL_REFUND"
        assert queue(db, Fact("weak", "tx-weak")) == "NEED_EVIDENCE"
        conn.execute("UPDATE orders SET state='PAID' WHERE id='old'")
        assert queue(db, Fact("old", "tx-old")) == "CHECK_UNPAID_CLOSE"
        assert view(conn, "old") == ("PAID", "CHECK_UNPAID_CLOSE", 3)

        assert queue(db, unpaid("rebound")) == "CHECK_UNPAID_CLOSE"
        conn.execute("UPDATE orders SET trade='tx-new-link' WHERE id='rebound'")
        assert view(conn, "rebound") == ("PENDING", "CHECK_UNPAID_CLOSE", 3)
        assert queue(db, Fact("rebound", "tx-new-link")) == "CHECK_UNPAID_CLOSE"

        # Abort the legacy sweep after CREATE TRIGGER. DDL must roll back too.
        conn.execute("""
            CREATE TRIGGER reject_sweep BEFORE UPDATE ON reconciliation
            BEGIN SELECT RAISE(ABORT, 'sweep failed'); END
        """)
        try:
            install_guard(db)
        except sqlite3.IntegrityError as exc:
            assert str(exc) == "sweep failed"
        else:
            raise AssertionError("upgrade unexpectedly succeeded")
        assert conn.execute("""
            SELECT 1 FROM sqlite_schema WHERE name='review_changed_order'
        """).fetchone() is None
        assert view(conn, "old")[1] == "CHECK_UNPAID_CLOSE"
        assert view(conn, "full")[1] == "CHECK_FULL_REFUND"
        conn.execute("DROP TRIGGER reject_sweep")
        conn.execute("""
            CREATE TRIGGER review_changed_order AFTER UPDATE ON orders
            BEGIN SELECT 1; END
        """)
        try:
            install_guard(db)
        except ValueError as exc:
            assert str(exc) == "unexpected order guard definition"
        else:
            raise AssertionError("accepted a different trigger with the same name")
        conn.execute("DROP TRIGGER review_changed_order")
        assert install_guard(db) == 3
        assert view(conn, "rebound") == ("PENDING", "CONFLICT", 3)
        assert view(conn, "old") == ("PAID", "CONFLICT", 3)
        assert view(conn, "full") == ("PAID", "CONFLICT", 0)
        assert view(conn, "weak")[1] == "NEED_EVIDENCE"
        assert queue(db, unpaid("new")) == "CHECK_UNPAID_CLOSE"
        assert install_guard(db) == 0
        assert view(conn, "new")[1] == "CHECK_UNPAID_CLOSE"
        conn.execute("UPDATE orders SET state='PAID' WHERE id='new'")
        assert view(conn, "new") == ("PAID", "CONFLICT", 3)
        print("upgrade: stale=PAID/close+rebound/close failed_sweep=rolled_back "
              "wrong_trigger=rejected quarantined=3 repeat=0 new_payment=conflict")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O so that checks execute")
    with TemporaryDirectory(prefix="payment-review-") as folder:
        verify_changes(Path(folder) / "current.db")
        verify_upgrade(Path(folder) / "legacy.db")
    print(f"PASS SQLite {sqlite3.sqlite_version} order review")
