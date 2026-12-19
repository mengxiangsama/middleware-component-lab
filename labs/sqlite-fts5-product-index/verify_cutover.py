"""An old title importer is still running when a catalog switches to versioned events."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from product_titles import CHECK, UPSERT, import_titles, rebuild_index, search_titles, write_batch
from verify_import import CONTROL, LATEST, OLD, RENAMED, REPLACE, connect, expect_sql_error, prepare
from verify_versions import BASE, check, rejects, versions
from versioned_titles import (
    ADVANCE, SCHEMA, BaselineMismatch, import_versioned_titles, initialize_versions,
)


INITIAL = [(101, 1, OLD[1]), (102, 1, CONTROL[1]), (103, 7, None)]
LATE = [RENAMED, (103, "old camera")]


def guard_names(db):
    return db.execute(
        "SELECT name FROM sqlite_schema WHERE type='trigger' AND name GLOB 'title_version_*'"
    ).fetchall()


def old_catalog(path):
    prepare(path)
    with connect(path) as db, write_batch(db):
        db.execute(SCHEMA)
        db.executemany(ADVANCE, INITIAL)


def verify_drift(path):
    old_catalog(path)
    with connect(path) as db:
        # Original writer order, before projection guards existed.
        with write_batch(db):
            db.execute(ADVANCE, (101, 5, LATEST[1]))
            db.execute(UPSERT, LATEST)
        with write_batch(db):
            db.executemany(UPSERT, LATE)
        db.execute(CHECK)
        rebuild_index(db)
        assert versions(db) == [(101, 5, LATEST[1]), *INITIAL[1:]]
        assert search_titles(db, "adapter") == [RENAMED]
        assert search_titles(db, "camera") == [LATE[1]]
        assert search_titles(db, "lamp") == []
        trusted = [(101, 5, "PUT", LATEST[1]), *BASE[1:]]
        with rejects(BaselineMismatch):
            initialize_versions(db, trusted)
        assert not guard_names(db) and not db.in_transaction
        print("PASS unguarded: rank=1 OK after rebuild, adapter=[101], camera=[103], upgrade refused")

        # Offline repair from the known fixture, never infer authority from rank=1.
        with write_batch(db):
            db.execute(UPSERT, LATEST)
            db.execute("DELETE FROM products WHERE id=103")
        initialize_versions(db, trusted)
    with connect(path) as db:
        check(db, [(101, 5, LATEST[1]), *INITIAL[1:]])
        assert len(guard_names(db)) == 3
        print("PASS verified repair + reopen: lamp=[101], camera=[], guards=3")


def verify_install(path):
    old_catalog(path)
    with connect(path) as writer, connect(path) as reader:
        # The active rows match in both bad snapshots.
        for bad in (BASE[:2], [*BASE[:2], (103, 6, "DELETE", None)]):
            with rejects(BaselineMismatch):
                initialize_versions(writer, bad)
        with rejects(BaselineMismatch):
            import_versioned_titles(writer, [(101, 2, "PUT", RENAMED[1])])
        assert not guard_names(writer)
        reader.execute("BEGIN")
        assert search_titles(reader, "charger") == [OLD, CONTROL]
        trace = []
        writer.set_trace_callback(trace.append)
        with expect_sql_error("SQLITE_BUSY"):
            initialize_versions(writer, BASE)
        writer.set_trace_callback(None)
        assert [s for s in trace if s in ("COMMIT", "ROLLBACK")] == ["COMMIT", "ROLLBACK"]
        assert not writer.in_transaction and not guard_names(writer)
        reader.execute("COMMIT")
        initialize_versions(writer, BASE)
        initialize_versions(writer, BASE)  # Same trusted snapshot, no duplicate triggers.
        assert len(guard_names(reader)) == 3
        check(reader, INITIAL)
        print("PASS upgrade: missing or older tombstone refused, busy COMMIT guards=0, retry twice guards=3")

        writer.execute("DROP TRIGGER title_version_delete")
        writer.execute("CREATE TRIGGER title_version_delete AFTER DELETE ON products BEGIN SELECT 1; END")
        with rejects(BaselineMismatch):
            initialize_versions(writer, BASE)
        with rejects(BaselineMismatch):
            import_versioned_titles(writer, [(101, 2, "DELETE", None)])
        check(reader, INITIAL)
        print("PASS changed trigger: upgrade and import refused")


def verify_old_writer_first(path):
    prepare(path)
    with connect(path) as legacy, connect(path) as owner:
        with write_batch(legacy):
            legacy.execute(UPSERT, RENAMED)
            with expect_sql_error("SQLITE_BUSY"):
                initialize_versions(owner, BASE)
            assert not owner.in_transaction
        with rejects(BaselineMismatch):
            initialize_versions(owner, BASE)
        assert not guard_names(owner)
        assert search_titles(owner, "adapter") == [RENAMED]
        # The refreshed source snapshot independently confirms the accepted change.
        initialize_versions(owner, [(101, 2, "PUT", RENAMED[1]), *BASE[1:]])
        check(legacy, [(101, 2, RENAMED[1]), *INITIAL[1:]])
        print("PASS legacy first: busy, old snapshot refused, confirmed v2 adapter=[101]")


def verify_existing_writer(path):
    prepare(path)
    with connect(path) as legacy, connect(path) as owner:
        import_titles(legacy, [OLD])  # Use this connection and UPSERT again after the DDL.
        initialize_versions(owner, BASE)
        assert import_versioned_titles(owner, [(101, 5, "PUT", LATEST[1])]) == {101: "APPLIED"}
        with rejects(ValueError):
            import_titles(legacy, LATE)
        assert not legacy.in_transaction
        current = [(101, 5, LATEST[1]), *INITIAL[1:]]
        for sql, args in (
            (UPSERT, RENAMED),
            (UPSERT, LATE[1]),
            (UPSERT, (104, "new camera")),
            (REPLACE, RENAMED),
            (REPLACE, LATE[1]),
            ("UPDATE products SET title='wrong' WHERE id=101", ()),
            ("UPDATE products SET rowid=104 WHERE id=101", ()),
            ("DELETE FROM products WHERE id=101", ()),
        ):
            with expect_sql_error("SQLITE_CONSTRAINT_TRIGGER"):
                legacy.execute(sql, args)
            assert not legacy.in_transaction
            check(owner, current)
        print("PASS open writer: plain import refused, 8 old SQL writes aborted, lamp=[101], camera=[]")

        # ABORT cancels the statement. The batch wrapper must undo earlier statements too.
        with expect_sql_error("SQLITE_CONSTRAINT_TRIGGER"):
            with write_batch(owner):
                owner.execute(ADVANCE, (102, 2, "cable"))
                owner.execute(UPSERT, (102, "cable"))
                owner.execute(UPSERT, LATE[1])
        check(legacy, current)
        remove = [(101, 6, "DELETE", None)]
        assert import_versioned_titles(owner, remove) == {101: "APPLIED"}
        with expect_sql_error("SQLITE_CONSTRAINT_TRIGGER"):
            legacy.execute(UPSERT, RENAMED)
        assert import_versioned_titles(owner, remove) == {101: "REPLAY"}
        check(legacy, [(101, 6, None), *INITIAL[1:]])
        assert import_versioned_titles(owner, [(101, 7, "PUT", "camera")]) == {101: "APPLIED"}
        check(legacy, [(101, 7, "camera"), *INITIAL[1:]])
        print("PASS batch rollback: charger=[102], delete v6 replay, explicit v7 restores camera=[101]")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without optimization to enable assertions")
    print("SQLite", sqlite3.sqlite_version)
    with TemporaryDirectory(prefix="title-cutover-") as directory:
        root = Path(directory)
        verify_drift(root / "drift.db")
        verify_install(root / "install.db")
        verify_old_writer_first(root / "first.db")
        verify_existing_writer(root / "writer.db")
    assert not root.exists()
