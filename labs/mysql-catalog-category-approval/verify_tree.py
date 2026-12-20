"""Real SQLite audit, scikit-learn preview, and isolated MySQL publication/approval."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from queue import Queue
import sqlite3
import sys

import pymysql
import sklearn


HERE = Path(__file__).resolve().parent
for dependency in ("scripts", "labs/mysql-commission-settlement", "labs/sklearn-catalog-category-review"):
    sys.path.insert(0, str(HERE.parents[1] / dependency))

from lab_mysql_docker import run
from approval import capture, confirm, query, stage
from tree_release import AUDIT, publish
from verify_approval import STALE, await_lock, exercise as original


ROWS = (
    (1, None, "商城"), (2, 1, "收藏"), (3, 1, "收藏"),
    (4, 2, "体育"), (5, 1, "日用"),
    (101, 4, "球星卡"), (102, 5, "玩具"), (103, 5, "美妆"),
)
RENAMED = tuple((i, parent, "运动" if i == 4 else name) for i, parent, name in ROWS)
MOVED = tuple((i, 3 if i == 4 else parent, name) for i, parent, name in RENAMED)


def null_control():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE staging_category(category_id INTEGER PRIMARY KEY "
                   "CHECK(category_id > 0), parent_id INTEGER, name TEXT NOT NULL) STRICT")
        db.executemany("INSERT INTO staging_category VALUES (?, ?, ?)",
                       [(None, None, "错根"), (101, 1, "球星卡")])
        paths = db.execute((AUDIT / "audit.sql").read_text(), {"max_depth": 8}).fetchall()
        assert paths[-1] == (101, "valid", "错根 / 球星卡", 1, "/101/1/")
        db.execute("DROP TABLE staging_category")
        db.execute((AUDIT / "staging.sql").read_text())
        try:
            db.execute("INSERT INTO staging_category VALUES (NULL, NULL, '错根')")
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("NULL created a parent")
    print("CONTROL INTEGER PRIMARY KEY assigned root 1; WITHOUT ROWID rejected missing ID")


def state(db):
    ((version, raw),) = query(db, "SELECT version_no,snapshot_body FROM tree_head")
    rules = query(db, "SELECT code,rule_rev,parent_code FROM category_rule ORDER BY code")
    return version, json.loads(raw), rules


def reject(db, version, rows, reason):
    old = state(db)
    try:
        publish(db, version, rows)
    except ValueError as exc:
        assert reason in str(exc), exc
    else:
        raise AssertionError("bad tree accepted")
    assert state(db) == old


def exercise(cfg):
    null_control()
    with closing(pymysql.connect(**cfg)) as setup:
        for script in ("schema.sql", "tree.sql"):
            for sql in (HERE / script).read_text(encoding="utf-8").split(";"):
                if sql.strip():
                    query(setup, sql)

    def connect():
        return closing(pymysql.connect(**cfg, database="catalog_review"))

    with connect() as db, connect() as observer:
        version = query(db, "SELECT VERSION()")[0][0]
        assert version.startswith("8.4.") and query(db, "SHOW STATUS LIKE 'Ssl_cipher'")[0][1]
        assert sklearn.__version__ == "1.8.0"
        print(f"SQLite {sqlite3.sqlite_version} + MySQL {version} TLS + scikit-learn {sklearn.__version__}")
        query(db, "INSERT INTO product VALUES (2,'积木拼装小机器人',1,NULL),(3,'球星签名收藏卡',1,NULL)")
        assert publish(db, 10, ROWS) == ("PUBLISHED", ("cards", "toy", "beauty"))
        assert stage(db, 21, capture(db, 1)) == "cards"
        assert stage(db, 22, capture(db, 2)) == "toy"
        assert stage(db, 23, capture(db, 3)) == "cards"
        reject(db, 11, ROWS[:-1], "incomplete")
        reject(db, 11, [(None, None, "根"), *ROWS[1:]], "invalid")
        reject(db, 11, [*ROWS, ROWS[0]], "duplicate")
        reject(db, 11, [(i, 4 if i == 2 else p, n) for i, p, n in ROWS], "invalid category path")
        reject(db, 11, [(i, 99 if i == 2 else p, n) for i, p, n in ROWS], "unknown parent")
        assert publish(db, 11, RENAMED) == ("PUBLISHED", ())
        preserved = state(observer)
        assert preserved[2] == (("beauty", 2, "general"), ("cards", 8, "sports"), ("toy", 3, "general"))
        assert preserved[1]["101"][2:] == ["/101/4/2/1/", "商城 / 收藏 / 运动 / 球星卡"]
        print("PASS missing, NULL, duplicate, cycle and unknown parent refused; display rename kept cards=8")

        def abort():
            assert state(observer) == preserved
            raise RuntimeError("interrupt before commit")

        try:
            publish(db, 12, MOVED, before_commit=abort)
        except RuntimeError as exc:
            assert str(exc) == "interrupt before commit"
        else:
            raise AssertionError("rollback expected")
        assert state(observer) == preserved
        assert confirm(db, 23) == ("APPROVED", 2)
        print("PASS rollback kept tree 11 and all rule revisions; pre-rename preview still approved")

        captured = capture(db, 1)
        owner = query(db, "SELECT CONNECTION_ID()")[0][0]
        ids = Queue()

        def approve():
            with connect() as reviewer:
                query(reviewer, "SET innodb_lock_wait_timeout=8")
                ids.put(query(reviewer, "SELECT CONNECTION_ID()")[0][0])
                return confirm(reviewer, 21)

        pending = []
        with ThreadPoolExecutor(max_workers=1) as pool:
            def while_locked():
                assert state(observer) == preserved
                pending.append(pool.submit(approve))
                await_lock(observer, pending[0], ids.get(timeout=3), owner)

            assert publish(db, 12, MOVED, before_commit=while_locked) == ("PUBLISHED", ("cards",))
            assert pending[0].result(timeout=6) == STALE

        current = state(observer)
        assert current[0] == 12 and current[1]["101"][2] == "/101/4/3/1/"
        assert preserved[1]["101"][3] == current[1]["101"][3]
        assert current[2] == (("beauty", 2, "general"), ("cards", 9, "sports"), ("toy", 3, "general"))
        assert stage(db, 24, captured) == "cards" and confirm(db, 24) == STALE
        assert query(db, "SELECT rev,category FROM product WHERE id=1") == ((4, None),)
        assert confirm(db, 22) == ("APPROVED", 2)
        assert query(db, "SELECT category FROM product WHERE id=2") == (("toy",),)
        print("PASS same label and parent sports; cards 8->9, PRIMARY wait then STALE_PREVIEW; toy approved")

        assert publish(db, 12, reversed(MOVED)) == ("REPLAY", ())
        reject(db, 12, RENAMED, "same version")
        reject(db, 11, RENAMED, "older tree")
        assert state(observer) == current
        assert publish(db, 13, RENAMED) == ("PUBLISHED", ("cards",))
        assert state(observer)[2][1] == ("cards", 10, "sports")
        assert confirm(db, 21) == STALE
        assert confirm(db, 23) == ("APPROVED", 2)  # Historical receipt only.
        assert stage(db, 25, capture(db, 1)) == "cards"
        assert confirm(db, 25) == confirm(db, 25) == ("APPROVED", 5)
        assert query(db, "SELECT id,rev,category FROM product ORDER BY id") == (
            (1, 5, "cards"), (2, 2, "toy"), (3, 2, "cards"))
        assert query(db, "SELECT id FROM preview WHERE approved_rev IS NOT NULL ORDER BY id") == (
            (22,), (23,), (25,))
        print("PASS reordered retry, conflict and older tree checked; move back cards=10, fresh approval rev=5 once")

        # A slower delivery of the former current version must recheck after
        # waiting, even if its payload would have been an exact replay before.
        other_branch = [(i, 3 if i == 5 else p, n) for i, p, n in RENAMED]
        assert stage(db, 26, capture(db, 2)) == "toy"
        pending.clear()

        def older():
            with connect() as late:
                query(late, "SET innodb_lock_wait_timeout=8")
                ids.put(query(late, "SELECT CONNECTION_ID()")[0][0])
                try:
                    publish(late, 13, RENAMED)
                except ValueError as exc:
                    assert str(exc) == "older tree"
                    return
                raise AssertionError("late tree was accepted")

        with ThreadPoolExecutor(max_workers=1) as pool:
            def race_head():
                pending.append(pool.submit(older))
                await_lock(observer, pending[0], ids.get(timeout=3), owner, "tree_head")

            assert publish(db, 14, other_branch, before_commit=race_head) == ("PUBLISHED", ("toy", "beauty"))
            pending[0].result(timeout=6)
        last = state(observer)
        assert last[0] == 14 and last[2] == (
            ("beauty", 3, "general"), ("cards", 10, "sports"), ("toy", 4, "general"))
        assert confirm(db, 26) == STALE
        assert confirm(db, 22) == ("APPROVED", 2)
        print("PASS late tree 13 waited then refused; tree 14 toy=4 beauty=3 cards=10; old receipt preserved")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--regression", action="store_true")
    if parser.parse_args().regression:
        def regression(cfg):
            with closing(pymysql.connect(**cfg)) as db:
                version = query(db, "SELECT VERSION()")[0][0]
                assert version.startswith("8.4.")
            original(cfg, None, expected_version=version)

        run("category-regression", regression)
    else:
        run("category-tree", exercise)
