"""Exercise out-of-order title snapshots with the real products table and FTS5."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event

from product_titles import CHECK, import_titles, rebuild_index, search_titles
from verify_import import (
    CONTROL, LATEST, OLD, RENAMED, connect, expect_sql_error, prepare, replace_title,
)
from versioned_titles import (
    BaselineMismatch, VersionConflict, import_versioned_titles, initialize_versions,
)


BASE = [(101, 1, "PUT", OLD[1]), (102, 1, "PUT", CONTROL[1]), (103, 7, "DELETE", None)]


@contextmanager
def rejects(kind):
    try:
        yield
    except kind:
        return
    raise AssertionError(f"expected {kind.__name__}")


def versions(db):
    return db.execute(
        "SELECT product_id, revision, title FROM product_title_versions ORDER BY product_id"
    ).fetchall()


def check(db, expected):
    live = [(pid, title) for pid, _, title in expected if title is not None]
    assert versions(db) == expected
    assert db.execute("SELECT id,title FROM products ORDER BY id").fetchall() == live
    for word in ("charger", "adapter", "lamp", "cable", "camera"):
        assert search_titles(db, word) == [(pid, t) for pid, t in live if word in t.split()], word
    db.execute(CHECK)


def show_unordered_failure(path):
    prepare(path)
    with connect(path) as db:
        import_titles(db, [LATEST])
        import_titles(db, [RENAMED])  # The older batch arrived last.
        db.execute(CHECK)
        rebuild_index(db)
        assert search_titles(db, "adapter") == [RENAMED]
        assert search_titles(db, "lamp") == []
        assert search_titles(db, "charger") == [CONTROL]
    print("PASS control: late unversioned import reverted 101, rank=1 passed, rebuild kept adapter")


def verify_baseline(path):
    prepare(path)
    with connect(path) as db:
        with rejects(BaselineMismatch):
            initialize_versions(db, BASE[:1])  # omits active 102
        with rejects(ValueError):
            initialize_versions(db, BASE + [(101, 2, "PUT", OLD[1])])
        assert not db.in_transaction
    replace_title(path, False)
    with connect(path) as db:
        updated = [(101, 2, "PUT", RENAMED[1]), *BASE[1:]]
        with expect_sql_error("SQLITE_CORRUPT_VTAB"):
            initialize_versions(db, updated)
        assert not db.in_transaction
        rebuild_index(db)
        initialize_versions(db, updated)
        with rejects(ValueError):
            import_titles(db, [LATEST])
        assert versions(db)[0] == (101, 2, RENAMED[1])
        assert search_titles(db, "adapter") == [RENAMED]
        assert search_titles(db, "lamp") == []
        # A direct edit to the version ledger is outside the projection guards.
        db.execute("UPDATE product_title_versions SET title=? WHERE product_id=101", (LATEST[1],))
        assert versions(db)[0] == (101, 2, LATEST[1])
        assert search_titles(db, "adapter") == [RENAMED]
        with rejects(BaselineMismatch):
            import_versioned_titles(db, updated)
    print("PASS cutover: invalid baselines, stale FTS and plain import refused; replay refused after ledger edit")


def verify_batches(path):
    prepare(path)
    active = [(101, 8, LATEST[1]), (102, 1, CONTROL[1]), (103, 7, None)]
    with connect(path) as db:
        initialize_versions(db, BASE)
        v5 = (101, 5, "PUT", LATEST[1])
        late = (101, 3, "PUT", RENAMED[1])
        assert import_versioned_titles(db, [v5, late, v5]) == {101: "APPLIED"}
        assert import_versioned_titles(db, [(101, 8, "PUT", LATEST[1])]) == {101: "APPLIED"}
        previous = db.total_changes
        assert import_versioned_titles(db, [(101, 7, "PUT", RENAMED[1])]) == {101: "STALE"}
        assert import_versioned_titles(db, [(101, 8, "PUT", LATEST[1])]) == {101: "REPLAY"}
        assert db.total_changes == previous
        check(db, active)
        print("PASS v5 then unchanged v8: v7 stale, v8 replay, zero writes, lamp=[101], charger=[102]")

        with rejects(VersionConflict):
            import_versioned_titles(db, [v5, (101, 9, "PUT", "camera"), (101, 5, "DELETE", None)])
        with rejects(VersionConflict):
            import_versioned_titles(db, [(102, 2, "PUT", "cable"), (101, 9, "PUT", "camera"),
                                         (101, 8, "DELETE", None)])
        with rejects(VersionConflict):
            import_versioned_titles(db, [(101, 8, "PUT", "camera")])
        for bad in [(101, True, "PUT", "x"), (101, 2**63, "PUT", "x"),
                    (101, 9, "PUT", None), (101, 9, "DELETE", "x")]:
            with rejects(ValueError):
                import_versioned_titles(db, [bad])
        assert not db.in_transaction
        check(db, active)
        print("PASS conflicts: same batch and current revision refused, 102 rollback, cable=[], rank=1 OK")

        removed = [(101, 9, "DELETE", None), (104, 4, "DELETE", None)]
        assert import_versioned_titles(db, removed) == {101: "APPLIED", 104: "APPLIED"}
        rebuild_index(db)
    with connect(path) as db:
        replay = [(101, 8, "PUT", LATEST[1]), (103, 6, "PUT", "camera"), (104, 3, "PUT", "camera")]
        assert import_versioned_titles(db, replay) == {101: "STALE", 103: "STALE", 104: "STALE"}
        assert import_versioned_titles(db, removed) == {101: "REPLAY", 104: "REPLAY"}
        with rejects(VersionConflict):
            import_versioned_titles(db, [(101, 9, "PUT", LATEST[1])])
        after = [(101, 9, None), *active[1:], (104, 4, None)]
        check(db, after)
        print("PASS rebuild + reopen: deleted 101, 103 and 104 stayed absent, charger=[102]")
        assert import_versioned_titles(db, [(101, 10, "PUT", "camera")]) == {101: "APPLIED"}
        check(db, [(101, 10, "camera"), *after[1:]])
        print("PASS explicit v10 PUT: camera=[101], lamp=[], adapter=[], rank=1 OK")


def verify_busy_commit(path):
    prepare(path)
    batch = [(101, 5, "DELETE", None), (105, 2, "PUT", "camera")]
    with connect(path) as writer, connect(path) as reader:
        initialize_versions(writer, BASE)
        reader.execute("BEGIN")
        assert search_titles(reader, "charger") == [OLD, CONTROL]
        trace = []
        writer.set_trace_callback(trace.append)
        with expect_sql_error("SQLITE_BUSY"):
            import_versioned_titles(writer, batch)
        assert [sql for sql in trace if sql in ("COMMIT", "ROLLBACK")] == ["COMMIT", "ROLLBACK"]
        assert not writer.in_transaction
        reader.execute("COMMIT")
    with connect(path) as db:
        check(db, [(101, 1, OLD[1]), (102, 1, CONTROL[1]), (103, 7, None)])
        assert import_versioned_titles(db, batch) == {101: "APPLIED", 105: "APPLIED"}
        check(db, [(101, 5, None), (102, 1, CONTROL[1]), (103, 7, None), (105, 2, "camera")])
        print("PASS busy COMMIT: delete and insert rolled back together, retry camera=[105], charger=[102]")


def verify_wal(path):
    prepare(path)
    with connect(path) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        initialize_versions(db, BASE)

    committing, release, expired = Event(), Event(), Event()

    def high_version():
        def pause(sql):
            if sql == "COMMIT":
                committing.set()
                if not release.wait(10):
                    expired.set()

        with connect(path) as writer:
            writer.set_trace_callback(pause)
            return import_versioned_titles(writer, [(101, 5, "PUT", LATEST[1])])

    older = [(101, 3, "PUT", RENAMED[1])]
    with connect(path) as reader, connect(path) as other, ThreadPoolExecutor(1) as pool:
        reader.execute("BEGIN")
        assert search_titles(reader, "charger") == [OLD, CONTROL]
        future = pool.submit(high_version)
        try:
            assert committing.wait(5)
            with expect_sql_error("SQLITE_BUSY"):
                import_versioned_titles(other, older)
            assert not other.in_transaction
        finally:
            release.set()
        assert future.result(timeout=5) == {101: "APPLIED"} and not expired.is_set()
        assert import_versioned_titles(other, older) == {101: "STALE"}
        assert search_titles(reader, "charger") == [OLD, CONTROL]
        assert search_titles(reader, "lamp") == [] and versions(reader)[0][1] == 1
        reader.execute("COMMIT")
        check(reader, [(101, 5, LATEST[1]), (102, 1, CONTROL[1]), (103, 7, None)])
        print("PASS WAL: v3 busy then stale, old snapshot v1, next read v5 with lamp=[101]")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without optimization to enable assertions")
    print("SQLite", sqlite3.sqlite_version)
    with TemporaryDirectory(prefix="sqlite-title-versions-") as directory:
        root = Path(directory)
        show_unordered_failure(root / "control.db")
        verify_baseline(root / "baseline.db")
        verify_batches(root / "batch.db")
        verify_busy_commit(root / "busy.db")
        # Use a conservative version check for the multi-connection WAL experiment.
        version = sqlite3.sqlite_version_info
        if version >= (3, 51, 3) or version in {(3, 50, 7), (3, 44, 6)}:
            verify_wal(root / "writers.db")
        else:
            print("SKIP WAL: use a SQLite release with the WAL-reset fix")
    assert not root.exists()
