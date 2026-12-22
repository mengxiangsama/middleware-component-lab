"""Rehearse an offline upgrade and replay legacy writers against two real SQLite files."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from product_titles import CHECK, UPSERT, rebuild_index, search_titles
from supplier_titles import import_supplier, preview, transfer, upgrade_suppliers
from verify_import import CONTROL, OLD, RENAMED, REPLACE, connect, expect_sql_error
from verify_suppliers import A, B, SNAPSHOT, check, opened, setup, state
from verify_versions import rejects
from versioned_titles import BaselineMismatch


ASSIGNMENTS = [(101, B, 2), (102, A, 1), (103, B, 1)]


def guards(db):
    return db.execute("SELECT name FROM sqlite_schema WHERE type='trigger' AND name GLOB 'supplier_guard_*'").fetchall()


def migrate(path):
    # Recreate the old file, retaining the FTS triggers and a completed transfer.
    with opened(path) as db, opened(path) as reader:
        for (name,) in guards(db):
            db.execute("DROP TRIGGER " + name)
        before = state(db)
        with rejects(BaselineMismatch):
            import_supplier(db, B, [(101, 2, "DELETE", None)])
        assert state(db) == before
        reader.execute(UPSERT, OLD)
        db.execute(CHECK)
        assert search_titles(db, "charger") == [OLD, CONTROL] and not search_titles(db, "adapter")
        with rejects(BaselineMismatch):
            upgrade_suppliers(db, SNAPSHOT, ASSIGNMENTS)
        assert not guards(db)
        print("PASS unguarded: rank=1 OK but charger=[101,102], adapter=[]; refused upgrade")

        # Restore the known fixture from the independent approved export.
        db.execute(UPSERT, RENAMED)
        for snapshot, owners in (
            (SNAPSHOT[:-1], ASSIGNMENTS),
            (SNAPSHOT[:3] + SNAPSHOT[4:], ASSIGNMENTS),
            (SNAPSHOT, [(101, B, 1)] + ASSIGNMENTS[1:]),
        ):
            with rejects(BaselineMismatch):
                upgrade_suppliers(db, snapshot, owners)
            assert not guards(db) and state(db) == before

        db.execute("INSERT INTO product_search(product_search,rowid,title) VALUES('delete',?,?)", RENAMED)
        with expect_sql_error("SQLITE_CORRUPT_VTAB"):
            upgrade_suppliers(db, SNAPSHOT, ASSIGNMENTS)
        assert not guards(db)
        rebuild_index(db)
        reader.execute("BEGIN")
        assert search_titles(reader, "adapter") == [RENAMED]
        trace = []
        db.set_trace_callback(trace.append)
        with expect_sql_error("SQLITE_BUSY"):
            upgrade_suppliers(db, SNAPSHOT, ASSIGNMENTS)
        db.set_trace_callback(None)
        assert "COMMIT" in trace and "ROLLBACK" in trace and not db.in_transaction
        reader.execute("COMMIT")
        assert not guards(db)
        for _ in range(2):
            upgrade_suppliers(db, SNAPSHOT, ASSIGNMENTS)
            assert len(guards(db)) == 4 and state(db) == before
            check(db, B, 2, RENAMED[1])
        # Reuse the writer and SQL prepared before migration on the same connection.
        with expect_sql_error("SQLITE_CONSTRAINT_TRIGGER"):
            reader.execute(UPSERT, OLD)
        assert state(reader) == before
        check(reader, B, 2, RENAMED[1])
    print("PASS upgrade: verified snapshot and index; busy COMMIT 0 guards, retry 4; old connection blocked")


def legacy(path):
    with opened(path) as db, connect(path) as old:
        before = state(db)
        for recursive in (0, 1):
            old.execute(f"PRAGMA recursive_triggers={recursive}")
            assert old.execute("PRAGMA recursive_triggers").fetchone() == (recursive,)
            for sql, params in (
                (UPSERT, OLD),
                (REPLACE, OLD),
                (REPLACE, RENAMED),
                ("UPDATE products SET title=? WHERE id=101", (OLD[1],)),
                ("UPDATE products SET title='COMPACT ADAPTER' WHERE id=101", ()),
                ("DELETE FROM products WHERE id=101", ()),
                ("UPDATE OR REPLACE products SET id=?, title=? WHERE id=101", CONTROL),
                ("INSERT INTO products VALUES(103,'unused camera')", ()),
                ("INSERT INTO products(title) VALUES('unused camera')", ()),
                ("INSERT INTO products VALUES(104,'new camera')", ()),
            ):
                with expect_sql_error("SQLITE_CONSTRAINT_TRIGGER"):
                    old.execute(sql, params)
                assert state(db) == before
                check(db, B, 2, RENAMED[1])

        old.execute("BEGIN")
        with expect_sql_error("SQLITE_CONSTRAINT_TRIGGER"):
            old.execute("DELETE FROM products WHERE id=101")
        assert old.in_transaction  # RAISE(ABORT) stops the statement only.
        old.execute("ROLLBACK")
        assert import_supplier(db, A, [(101, 901, "PUT", "bright lamp")]) == {101: "CANDIDATE"}
        check(db, B, 2, RENAMED[1])
        assert import_supplier(db, B, [(101, 2, "DELETE", None)]) == {101: "OWNER"}
        with expect_sql_error("SQLITE_CONSTRAINT_TRIGGER"):
            old.execute(REPLACE, RENAMED)
        check(db, B, 2, None)
        assert import_supplier(db, B, [(101, 3, "PUT", "office speaker")]) == {101: "OWNER"}
        check(db, B, 2, "office speaker")
        assert search_titles(db, "speaker") == [(101, "office speaker")]
    print(f"PASS {path.stem}: 10 legacy statements x recursive OFF/ON blocked; owner delete, restore speaker=[101]")


def altered(path):
    with opened(path) as db:
        before = state(db)
        review = preview(db, 101, A)
        db.execute("DROP TRIGGER supplier_guard_update")
        db.execute("CREATE TRIGGER supplier_guard_update AFTER UPDATE ON products BEGIN SELECT 1; END")
        with rejects(BaselineMismatch):
            transfer(db, review)
        with rejects(BaselineMismatch):
            upgrade_suppliers(db, SNAPSHOT, ASSIGNMENTS)
        assert state(db) == before
        check(db, B, 2, RENAMED[1])
    print("PASS altered trigger: transfer and upgrade refused, generation=2")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    print("SQLite supplier guards", sqlite3.sqlite_version)
    with TemporaryDirectory(prefix="sqlite-supplier-guards-") as directory:
        root = Path(directory)
        for name in ("fresh", "upgraded"):
            path = root / (name + ".db")
            setup(path)
            with opened(path) as connection:
                assert transfer(connection, preview(connection, 101, B)) == 2
            if name == "upgraded":
                migrate(path)
            legacy(path)
        altered_path = root / "altered.db"
        setup(altered_path)
        with opened(altered_path) as db:
            assert transfer(db, preview(db, 101, B)) == 2
        altered(altered_path)
    assert not root.exists()
