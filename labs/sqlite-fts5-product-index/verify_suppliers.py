"""Check supplier authority against a real external-content FTS5 index and independent readers."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from product_titles import CHECK, UPSERT, import_titles, rebuild_index, search_titles
from supplier_titles import ReviewChanged, import_supplier, initialize_suppliers, preview, transfer
from verify_import import CONTROL, LATEST, OLD, RENAMED, connect, expect_sql_error, prepare
from verify_versions import rejects
from versioned_titles import BaselineMismatch, VersionConflict, import_versioned_titles, initialize_versions


A, B = 10, 20
OWNERS = [(101, A), (102, A), (103, B)]
SNAPSHOT = [
    (101, A, 900, "PUT", OLD[1]),
    (101, B, 1, "PUT", RENAMED[1]),
    (102, A, 2, "PUT", CONTROL[1]),
    (103, B, 4, "DELETE", None),
    (103, A, 99, "PUT", "unused camera"),
]


@contextmanager
def opened(path):
    with connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        yield db


def setup(path):
    prepare(path)
    with opened(path) as db:
        initialize_suppliers(db, SNAPSHOT, OWNERS)


def state(db):
    return (
        db.execute("SELECT * FROM supplier_titles ORDER BY product_id,supplier").fetchall(),
        db.execute("SELECT * FROM title_owners ORDER BY product_id").fetchall(),
        db.execute("SELECT * FROM products ORDER BY id").fetchall(),
    )


def check(db, owner, generation, title):
    assert not db.in_transaction
    sources, owners, live = state(db)
    assert owners == [(101, owner, generation), (102, A, 1), (103, B, 1)]
    assert [s[3] for s in sources if s[:2] == (101, owner)] == [title]
    assert live == ([(101, title)] if title is not None else []) + [CONTROL]
    for word in ("charger", "adapter", "lamp", "camera", "cable", "speaker"):
        assert search_titles(db, word) == [(pid, t) for pid, t in live if word in t.split()], word
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    db.execute(CHECK)


def counterexample(path):
    # Deliberately conflate suppliers by sending B to A's single-source importer.
    prepare(path)
    with opened(path) as db:
        initialize_versions(db, [(101, 900, "PUT", OLD[1]), (102, 2, "PUT", CONTROL[1])])
        with rejects(ValueError):
            initialize_suppliers(db, SNAPSHOT, OWNERS)
        assert import_versioned_titles(db, [(101, 1, "PUT", RENAMED[1])]) == {101: "STALE"}
        assert search_titles(db, "adapter") == []
        assert search_titles(db, "charger") == [OLD, CONTROL]
        db.execute(CHECK)
    print("PASS control: comparing B v1 to A v900 dropped the approved adapter, FTS integrity still OK")


def cutover(path):
    prepare(path)
    with opened(path) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        with rejects(ValueError):
            initialize_suppliers(db, SNAPSHOT, OWNERS)
        db.execute("PRAGMA foreign_keys=ON")
        for invalid in (OWNERS[:2], [(101, B), *OWNERS[1:]]):
            with rejects(BaselineMismatch):
                initialize_suppliers(db, SNAPSHOT, invalid)
            assert not db.execute("SELECT name FROM sqlite_schema WHERE name IN "
                                  "('supplier_titles','title_owners')").fetchall()
        initialize_suppliers(db, SNAPSHOT, OWNERS)
        check(db, A, 1, OLD[1])
        before = state(db)
        with rejects(ValueError):
            import_supplier(db, B, [(102, 100, "PUT", "unknown cable")])
        with rejects(VersionConflict):
            import_supplier(db, A, [(102, 3, "PUT", "new cable"), (101, 900, "DELETE", None)])
        assert state(db) == before
        check(db, A, 1, OLD[1])
        review = preview(db, 101, B)
        with rejects(ValueError):
            import_titles(db, [LATEST])
        with rejects(ValueError):
            initialize_versions(db, [(101, 900, "PUT", OLD[1]), (102, 2, "PUT", CONTROL[1])])
        with rejects(ValueError):
            import_versioned_titles(db, [(101, 901, "PUT", LATEST[1])])
        assert state(db) == before
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name='product_title_versions'").fetchall()
        print("PASS mode: plain and single-source imports refused, both initialization orders fenced")
        with expect_sql_error("SQLITE_CONSTRAINT_TRIGGER"):
            db.execute(UPSERT, LATEST)
        assert state(db) == before
        # Inject drift only in this test file. Restore the rules before testing
        # the application checks so a missing rule cannot mask a bad title.
        rules = db.execute(
            "SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND name GLOB 'supplier_guard_*'"
        ).fetchall()
        assert len(rules) == 4
        for name, _ in rules:
            db.execute("DROP TRIGGER " + name)
        db.execute(UPSERT, LATEST)
        for _, sql in rules:
            db.execute(sql)
        db.execute(CHECK)
        with rejects(BaselineMismatch):
            preview(db, 101, B)
        with rejects(BaselineMismatch):
            transfer(db, review)
        with rejects(BaselineMismatch):
            import_supplier(db, A, [(101, 900, "PUT", OLD[1])])
    print("PASS baseline: missing owner, wrong title, unknown supplier and bypass refused; batch rolled back")


def switches(path):
    setup(path)
    with opened(path) as db, opened(path) as other:
        approval = preview(db, 101, B)
        assert (approval.owner_revision, approval.candidate_revision) == (900, 1)
        with rejects(VersionConflict):
            import_supplier(other, B, [(101, 1, "PUT", "new cable")])
        assert transfer(other, approval) == 2
        check(db, B, 2, RENAMED[1])
        with rejects(ReviewChanged):
            transfer(db, approval)
        back = preview(db, 101, A)
        assert transfer(other, back) == 3
        # Both suppliers and both revisions match the first review again. Only generation differs.
        with rejects(ReviewChanged):
            transfer(db, approval)
        check(db, A, 3, OLD[1])
        assert transfer(db, preview(db, 101, B)) == 4
        assert import_supplier(other, A, [(101, 901, "PUT", LATEST[1])]) == {101: "CANDIDATE"}
        assert preview(db, 101, A).candidate_title == LATEST[1]
        check(db, B, 4, RENAMED[1])
        print("PASS handover: B v1 beat A v900 by approval, old A-B-A review refused, A v901 stayed hidden")

        assert import_supplier(db, B, [(101, 2, "DELETE", None)]) == {101: "OWNER"}
        assert import_supplier(other, A, [(101, 902, "PUT", "new camera")]) == {101: "CANDIDATE"}
        assert import_supplier(other, B, [(101, 1, "PUT", RENAMED[1])]) == {101: "STALE"}
        assert import_supplier(other, B, [(101, 2, "DELETE", None)]) == {101: "REPLAY"}
        rebuild_index(db)
    with opened(path) as db:
        check(db, B, 4, None)
        assert (101, B, 2, None) in state(db)[0]
        assert preview(db, 101, A).candidate_title == "new camera"
        assert import_supplier(db, B, [(101, 3, "PUT", "office speaker")]) == {101: "OWNER"}
        check(db, B, 4, "office speaker")
        assert import_supplier(db, A, [(101, 903, "DELETE", None)]) == {101: "CANDIDATE"}
        with rejects(ReviewChanged):
            preview(db, 101, A)
        check(db, B, 4, "office speaker")
    print("PASS delete: no fallback after rebuild and reopen; explicit B v3 restored 101, deleted A refused")


def revised_review(path):
    setup(path)
    with opened(path) as db, opened(path) as writer:
        for source, version, title in ((B, 2, RENAMED[1]), (A, 901, OLD[1]), (B, 901, OLD[1])):
            old = preview(db, 101, B)
            import_supplier(writer, source, [(101, version, "PUT", title)])
            with rejects(ReviewChanged):
                transfer(db, old)
            check(db, A, 1, OLD[1])
        assert transfer(db, preview(db, 101, B)) == 2
        check(db, B, 2, OLD[1])
        assert import_supplier(writer, A, [(101, 902, "PUT", "late cable")]) == {101: "CANDIDATE"}
        assert import_supplier(writer, B, [(101, 902, "PUT", LATEST[1])]) == {101: "OWNER"}
        check(db, B, 2, LATEST[1])
    print("PASS review: either revision changed => reject; same-title switch advanced generation, lamp=[101]")


def busy(path):
    setup(path)
    with opened(path) as writer, opened(path) as reader:
        original = state(reader)
        approval = preview(reader, 101, B)
        reader.execute("BEGIN")
        assert search_titles(reader, "charger") == [OLD, CONTROL]
        log = []
        writer.set_trace_callback(log.append)
        with expect_sql_error("SQLITE_BUSY"):
            transfer(writer, approval)
        writer.set_trace_callback(None)
        assert "COMMIT" in log and "ROLLBACK" in log and not writer.in_transaction
        assert state(reader) == original
        reader.execute("COMMIT")
    with opened(path) as db:
        assert state(db) == original
        check(db, A, 1, OLD[1])
        assert transfer(db, approval) == 2
        check(db, B, 2, RENAMED[1])
        assert search_titles(db, "charger") == [CONTROL]
    print("PASS busy COMMIT: owner, generation and index rolled back; retry adapter=[101], charger=[102]")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    print("SQLite suppliers", sqlite3.sqlite_version)
    with TemporaryDirectory(prefix="sqlite-title-suppliers-") as directory:
        root = Path(directory)
        for test in (counterexample, cutover, switches, revised_review, busy):
            test(root / (test.__name__ + ".db"))
    assert not root.exists()
