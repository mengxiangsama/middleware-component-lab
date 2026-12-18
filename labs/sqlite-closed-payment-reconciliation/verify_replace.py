"""Exercise an order sync that must preserve local payment review history."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import Fact, GUARDS, ORDER_GUARD, SCHEMA, TABLES, install_guard, queue
from verify_changes import refunded, seed, unpaid, view

REPLACE = "INSERT OR REPLACE INTO orders VALUES "
PAID_ROW = "('one','tx-one','CNY',1990,'PAID',3)"
BEFORE = ("PENDING", "CHECK_UNPAID_CLOSE", 3)
AFTER = ("PAID", "CONFLICT", 3)


def connect(db):
    conn = sqlite3.connect(db, isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA recursive_triggers=OFF")
    return conn


def sync_paid(conn, order_id, trade, currency, amount_minor):
    """Apply a trusted, already matched payment fixture, never a raw callback."""
    if conn.in_transaction:
        raise ValueError("sync needs an idle connection")
    key = (order_id, trade, currency, amount_minor)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        changed = conn.execute("""
            UPDATE orders SET state='PAID'
            WHERE id=? AND trade=? AND currency=? AND amount_minor=? AND state='PENDING'
        """, key).rowcount
        if changed == 1:
            return "applied"
        row = conn.execute("""
            SELECT state FROM orders
            WHERE id=? AND trade=? AND currency=? AND amount_minor=?
        """, key).fetchone()
        if row == ("PAID",):
            return "replay"
        raise ValueError("unmatched payment")


def reject(operation, message):
    try:
        operation()
    except sqlite3.IntegrityError as exc:
        assert exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_TRIGGER
        assert str(exc) == message
    else:
        raise AssertionError(f"expected trigger rejection: {message}")


def snapshot(conn):
    return (conn.execute("SELECT * FROM orders ORDER BY id").fetchall(),
            conn.execute("SELECT * FROM reconciliation ORDER BY order_id").fetchall())


def verify_sync(db, recursive):
    with closing(connect(db)) as writer, closing(connect(db)) as reader:
        writer.executescript(SCHEMA)
        writer.execute(f"PRAGMA recursive_triggers={recursive}")
        assert writer.execute("PRAGMA recursive_triggers").fetchone() == (recursive,)
        seed(writer, {"one": False, "other": False, "full": True})
        assert queue(db, unpaid("one")) == BEFORE[1]
        assert queue(db, refunded("full")) == "CHECK_FULL_REFUND"
        original = snapshot(reader)
        # "other" has no review. Even enabled foreign keys cannot save this
        # order if its unique trade is taken by another row via REPLACE.
        for stmt in (
            REPLACE + PAID_ROW,
            REPLACE + "('one','tx-new','CNY',1990,'PAID',0)",
            REPLACE + "('new','tx-other','CNY',1990,'PAID',0)",
            REPLACE + "('one','tx-other','CNY',1990,'PAID',0)",
            REPLACE + "('full','tx-full','CNY',1990,'PENDING',0)",
            "INSERT INTO orders VALUES " + PAID_ROW + " ON CONFLICT(id) DO NOTHING",
        ):
            reject(lambda: writer.execute(stmt), "order or trade already exists")
            assert snapshot(reader) == original
        for stmt in ("UPDATE OR REPLACE orders SET trade='tx-other' WHERE id='one'",
                     "UPDATE orders SET id='renamed' WHERE id='other'"):
            reject(lambda: writer.execute(stmt), "order identity conflict")
            assert snapshot(reader) == original
        reject(lambda: writer.execute("DELETE FROM orders WHERE id='other'"),
               "retain order for reconciliation")
        assert snapshot(reader) == original

        # ABORT rolls back the statement. The caller must roll back prior work.
        writer.execute("BEGIN IMMEDIATE")
        seed(writer, {"early": False})
        batch = REPLACE + "('new','tx-new','CNY',1990,'PAID',0)," + PAID_ROW
        reject(lambda: writer.execute(batch), "order or trade already exists")
        assert view(writer, "new") is None and view(writer, "early") is not None
        assert snapshot(reader) == original
        writer.rollback()
        assert snapshot(reader) == original
        assert view(reader, "one") == BEFORE
        try:
            sync_paid(writer, "one", "tx-other", "CNY", 1990)
        except ValueError as exc:
            assert str(exc) == "unmatched payment"
        else:
            raise AssertionError("another order's payment accepted")
        assert snapshot(reader) == original
        key = ("one", "tx-one", "CNY", 1990)
        assert sync_paid(writer, *key) == "applied"
        assert view(reader, "one") == AFTER
        paid = snapshot(reader)
        assert sync_paid(writer, *key) == "replay"
        assert queue(db, Fact("one", "tx-one")) == "CONFLICT"
        assert snapshot(reader) == paid
        assert view(reader, "other") == ("PENDING", None, 3)
        assert view(reader, "full") == ("PAID", "CHECK_FULL_REFUND", 0)
        assert reader.execute("PRAGMA foreign_key_check").fetchall() == []
        print(f"recursive={recursive}: id/trade/both/delete/rekey=blocked "
              "batch=rolled_back mismatched=rejected sync=applied+replay "
              "one=PAID/CONFLICT/3 other=PENDING/no-review/3 full=CHECK_FULL_REFUND")


def verify_race(db):
    with closing(connect(db)) as first, closing(connect(db)) as sync:
        first.executescript(SCHEMA)
        seed(first, {"one": False})
        assert queue(db, unpaid("one")) == BEFORE[1]
        first.execute("BEGIN IMMEDIATE")
        first.execute("UPDATE orders SET state='PAID' WHERE id='one'")
        sync.execute("PRAGMA busy_timeout=0")
        key = ("one", "tx-one", "CNY", 1990)
        try:
            sync_paid(sync, *key)
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
        else:
            raise AssertionError("second writer did not wait for the payment")
        assert view(sync, "one") == BEFORE
        first.commit()
        assert sync_paid(sync, *key) == "replay"
        assert view(sync, "one") == AFTER
        print("race: SQLITE_BUSY first_writer=committed retry=replay one=PAID/CONFLICT/3")


def verify_orphan(db):
    with closing(connect(db)) as old:
        old.executescript(TABLES + ORDER_GUARD + ";")
        seed(old, {"one": False})
        assert queue(db, unpaid("one")) == BEFORE[1]
        # Simulate an old importer that did not enable foreign keys.
        old.execute("PRAGMA foreign_keys=OFF")
        old.execute("DELETE FROM orders WHERE id='one'")
        before = snapshot(old)
        try:
            install_guard(db)
        except ValueError as exc:
            assert str(exc) == "orphaned reconciliation"
        else:
            raise AssertionError("upgrade accepted an orphan")
        assert snapshot(old) == before
        assert old.execute("SELECT name FROM sqlite_schema WHERE type='trigger'").fetchall() == [
            ("review_changed_order",)
        ]
        print("orphan: upgrade=blocked original_review=kept")


def verify_migration(db):
    with closing(connect(db)) as old, closing(connect(db)) as reader:
        old.executescript(TABLES + ORDER_GUARD + ";")
        seed(old, {"one": False, "other": False, "full": True, "new": False})
        assert queue(db, unpaid("one")) == BEFORE[1]
        assert queue(db, refunded("full")) == "CHECK_FULL_REFUND"
        assert view(reader, "one") == BEFORE
        old.execute(REPLACE + PAID_ROW)
        assert queue(db, Fact("one", "tx-one")) == BEFORE[1]
        assert view(reader, "one") == ("PAID", BEFORE[1], 3)
        old.execute(REPLACE + "('extra','tx-other','CNY',1990,'PAID',0)")
        assert view(reader, "other") is None
        assert view(reader, "extra") == ("PAID", None, 0)
        assert reader.execute("PRAGMA foreign_key_check").fetchall() == []
        print("old: one=PAID/CHECK_UNPAID_CLOSE/3 other=missing fk_errors=0")

        def guards():
            return dict(reader.execute("""
                SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND tbl_name='orders'
            """))

        old.execute("""
            CREATE TRIGGER fail_sweep BEFORE UPDATE ON reconciliation
            BEGIN SELECT RAISE(ABORT, 'cannot quarantine'); END
        """)
        stale = snapshot(reader)
        reject(lambda: install_guard(db), "cannot quarantine")
        assert snapshot(reader) == stale
        assert guards() == {"review_changed_order": ORDER_GUARD}
        old.execute("DROP TRIGGER fail_sweep")
        assert install_guard(db) == 2
        assert guards() == GUARDS
        assert view(reader, "one") == AFTER
        assert view(reader, "full") == ("PAID", "CONFLICT", 0)
        assert view(reader, "other") is None  # Cannot rebuild a missing order.
        assert queue(db, unpaid("new")) == BEFORE[1]
        assert install_guard(db) == 0
        assert view(reader, "new") == BEFORE
        reject(lambda: old.execute(REPLACE + PAID_ROW), "order or trade already exists")
        print("upgrade: failed=original_guard_only quarantined=2 missing=still_missing "
              "repeat=0 fresh_review=kept old_writer=blocked")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O so that checks execute")
    with TemporaryDirectory(prefix="payment-sync-") as folder:
        verify_migration(Path(folder) / "legacy.db")
        verify_orphan(Path(folder) / "orphan.db")
        verify_race(Path(folder) / "race.db")
        for flag in (0, 1):
            verify_sync(Path(folder) / f"current-{flag}.db", flag)
    print(f"PASS SQLite {sqlite3.sqlite_version} order sync")
