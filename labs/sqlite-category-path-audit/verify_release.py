"""Run from the repository root with python3 -B labs/sqlite-category-path-audit/verify_release.py."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event

from release import AUDIT, Approval, bind, connect, current, initialize, publish

if not __debug__:
    raise RuntimeError("Run without -O; assertions verify the database state")

OLD = ((1, None, "商城"), (10, 1, "运动"), (11, 10, "鞋"), (12, 10, "服饰"), (20, 1, "配饰"))
NEW = OLD[:3] + ((14, 10, "新服饰"), (15, 11, "跑鞋"), OLD[-1])
PLAN = Approval(1, NEW, (12,), (("shoe", 11, 1, 15), ("coat", 12, 1, 14)))
BEFORE = [("belt", 20, 1), ("coat", 12, 1), ("shoe", 11, 1)]
AFTER = [("belt", 20, 1), ("coat", 14, 2), ("shoe", 15, 2)]


def rows(db, table):
    return db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()


def snapshot(db):
    return [rows(db, table) for table in ("public_category", "sku_assignment", "retired_category",
                                         "release_receipt", "staging_category")]


def verify(db, revision):
    tree, bindings, retired, receipts, staging = snapshot(db)
    assert current(db) == len(receipts) == revision
    assert [r[:2] for r in receipts] == [(1, "initial"), (2, "split")][:revision]
    assert [r[:3] for r in tree] == staging == list(OLD if revision == 1 else NEW)
    assert bindings == (BEFORE if revision == 1 else AFTER)
    assert retired == ([] if revision == 1 else [(12, 2)])
    paths = {r[0]: r[-1] for r in tree}
    assert paths[11] == "商城 / 运动 / 鞋"
    if revision == 2:
        assert paths[15] == "商城 / 运动 / 鞋 / 跑鞋" and paths[14] == "商城 / 运动 / 新服饰"
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


def seed(path):
    with closing(connect(path)) as db:
        initialize(db)
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert db.execute("PRAGMA synchronous").fetchone() == (2,)
        assert publish(db, "initial", Approval(0, OLD, (), ()), OLD) == 1
        for sku, leaf, _ in BEFORE:
            bind(db, 1, sku, 0, leaf)
        verify(db, 1)


def reject(db, message, function, *args):
    before = snapshot(db)
    try:
        function(db, *args)
    except ValueError as error:
        assert str(error) == message, error
    else:
        raise AssertionError("missing rejection: " + message)
    assert not db.in_transaction and snapshot(db) == before


def ancestry(path):
    # Both branches have the same label. The immediate parent of 11 and 12 stays 10.
    old = OLD[:1] + ((30, 1, "专区"), (31, 1, "专区"), (10, 30, "运动")) + OLD[2:]
    new = tuple((10, 31, name) if key == 10 else (key, parent, name)
                for key, parent, name in old)
    plan = Approval(1, new, (), (("shoe", 11, 1, 11), ("coat", 12, 1, 12)))
    with closing(connect(path)) as db:
        initialize(db)
        publish(db, "initial", Approval(0, old, (), ()), old)
        for sku, leaf, _ in BEFORE:
            bind(db, 1, sku, 0, leaf)
        labels = db.execute("SELECT category_id, path FROM public_category ORDER BY 1").fetchall()
        for moves in [(), plan.moves[:1], plan.moves + (("belt", 20, 1, 20),)]:
            reject(db, "reapprove affected bindings", publish, "move", replace(plan, moves=moves), new)
        bind(db, 1, "shoe", 1, 20)
        bind(db, 1, "shoe", 2, 11)
        reject(db, "reapprove affected bindings", publish, "move", plan, new)
        approved = replace(plan, moves=(("shoe", 11, 3, 11), plan.moves[1]))
        assert publish(db, "move", approved, new) == 2
        assert db.execute("SELECT category_id, path FROM public_category ORDER BY 1").fetchall() == labels
        assert db.execute("SELECT parent_id FROM public_category WHERE category_id=10").fetchone() == (31,)
        assert rows(db, "sku_assignment") == [("belt", 20, 1), ("coat", 12, 2), ("shoe", 11, 4)]
        saved = snapshot(db)
    with closing(connect(path)) as db:
        assert publish(db, "move", approved, reversed(new)) == 2
        assert snapshot(db) == saved
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        print("same labels, ancestor 30->31: incomplete/extra/stale blocked; shoe v4 coat v2 belt v1 replay=2")


def invalid(path):
    seed(path)
    with closing(connect(path)) as db:
        # Removing an entire leaf leaves no dangling parent. The path audit alone passes.
        missing = OLD[:3] + OLD[4:]
        db.execute("BEGIN")
        db.execute("DELETE FROM staging_category WHERE category_id=12")
        audit = db.execute(AUDIT, {"max_depth": 32}).fetchall()
        assert len(audit) == 4 and all(r[1] == "valid" for r in audit)
        db.execute("ROLLBACK")
        reject(db, "delivery differs from approval", publish, "lost", Approval(1, OLD, (), ()), missing)
        reject(db, "delivery differs from approval", publish, "split", PLAN, NEW[:-1] + ((20, 10, "配饰"),))
        reject(db, "duplicate ID or wrong root", publish, "split", PLAN, NEW + (NEW[0],))
        reject(db, "invalid integer", publish, "split", PLAN, ((True, None, "商城"),) + NEW[1:])
        reject(db, "retirement list mismatch", publish, "split", replace(PLAN, retire=()), NEW)
        reject(db, "reapprove affected bindings", publish, "split", replace(PLAN, moves=PLAN.moves[1:]), NEW)
        bad = (("shoe", 11, 1, 10), PLAN.moves[1])
        reject(db, "move must target a leaf", publish, "split", replace(PLAN, moves=bad), NEW)
        cycle = NEW[:1] + ((10, 11, "运动"),) + NEW[2:]
        reject(db, "invalid parent chain", publish, "split", replace(PLAN, nodes=cycle), cycle)
        # A duplicate SKU insert must not overwrite the original binding.
        try:
            bind(db, 1, "coat", 0, 20)
        except sqlite3.IntegrityError as error:
            assert error.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY
        else:
            raise AssertionError("duplicate SKU accepted")
        assert not db.in_transaction
        verify(db, 1)
        bind(db, 1, "coat", 1, 20)
        bind(db, 1, "coat", 2, 12)
        reject(db, "stale binding", bind, 1, "coat", 1, 20)
        reject(db, "reapprove affected bindings", publish, "split", PLAN, NEW)
        assert ("coat", 12, 3) in rows(db, "sku_assignment")
        print("valid=4/4 lost=12 blocked; wrong tree, retirement, split, target, cycle, ABA blocked")


def compete(path, writer, loser, reader):
    # Park a real writer just before SQLite executes COMMIT. Other connections stay independent.
    entered, resume = Event(), Event()

    def job():
        def pause(sql):
            if sql == "COMMIT":
                entered.set()
                resume.wait(8)

        with closing(connect(path)) as db:
            db.set_trace_callback(pause)
            writer(db)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(job)
        try:
            assert entered.wait(5)
            with closing(connect(path)) as db:
                try:
                    loser(db)
                except sqlite3.OperationalError as error:
                    assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY
                else:
                    raise AssertionError("expected SQLITE_BUSY")
            reader.execute("BEGIN")
            verify(reader, 1)
        finally:
            resume.set()
        future.result(timeout=5)
    verify(reader, 1)
    reader.execute("COMMIT")


def split(db):
    return publish(db, "split", PLAN, NEW)


def concurrent(root):
    path = root / "bind-first.db"
    seed(path)
    with closing(connect(path)) as reader:
        compete(path, lambda db: bind(db, 1, "late", 0, 11), split, reader)
        reject(reader, "reapprove affected bindings", split)
        assert ("late", 11, 1) in rows(reader, "sku_assignment")
        amended = replace(PLAN, moves=PLAN.moves + (("late", 11, 1, 15),))
        assert publish(reader, "reapproved", amended, NEW) == 2
        assert ("late", 15, 2) in rows(reader, "sku_assignment")
    path = root / "publish-first.db"
    seed(path)
    with closing(connect(path)) as db:
        compete(path, split, lambda other: bind(other, 1, "late", 0, 11), db)
        verify(db, 2)
        reject(db, "stale catalog", bind, 1, "late", 0, 11)
        reject(db, "not an active leaf", bind, 2, "late", 0, 11)
        reject(db, "not an active leaf", bind, 2, "late", 0, 12)
        reject(db, "stale catalog", publish, "other", PLAN, NEW)
        restored = NEW + (OLD[3],)
        reject(db, "retired ID reused", publish, "restore", Approval(2, restored, (), ()), restored)
        renamed = NEW[:-1] + ((20, 1, "饰品"),)
        assert publish(db, "rename", Approval(2, renamed, (), ()), renamed) == 3
        before = snapshot(db)
        assert publish(db, "split", PLAN, reversed(NEW)) == 2
        assert current(db) == 3 and snapshot(db) == before
        reject(db, "request key conflict", publish, "split", replace(PLAN, base=3), NEW)
        print("SQLITE_BUSY x2; reapproved late SKU; reader=1->1->2; replay=2 current=3")


def child(phase, path):
    db = connect(path)
    if phase == "before":
        db.set_trace_callback(lambda sql: os._exit(31) if sql == "COMMIT" else None)
    split(db)
    os._exit(32)


def recover(path):
    seed(path)
    for phase, exit_code, revision in (("before", 31, 1), ("after", 32, 2)):
        script = "import sys; from verify_release import child; child(*sys.argv[1:])"
        proc = subprocess.run([sys.executable, "-B", "-c", script, phase, path],
                              cwd=Path(__file__).resolve().parent, timeout=10)
        assert proc.returncode == exit_code
        with closing(connect(path)) as db:
            verify(db, revision)
            if revision == 2:
                assert split(db) == 2
                verify(db, 2)
                print("exit before/after COMMIT -> 1/2; replay assignments", rows(db, "sku_assignment"))
                print("retired", rows(db, "retired_category"), "integrity=ok foreign_key_check=clean")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Run without arguments")
    else:
        print("Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version)
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            ancestry(root / "ancestry.db")
            invalid(root / "invalid.db")
            concurrent(root)
            recover(root / "crash.db")
