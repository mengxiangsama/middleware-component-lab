"""Audit one isolated, in-memory SQLite staging snapshot, then gate publication."""
from contextlib import closing
from pathlib import Path
import sqlite3

if not __debug__:
    raise SystemExit("enable assertions")

audit_sql = Path(__file__).with_name("audit.sql").read_text(encoding="utf-8")
with closing(sqlite3.connect(":memory:")) as db, db:
    db.execute(Path(__file__).with_name("staging.sql").read_text(encoding="utf-8"))
    db.executescript("""
        CREATE TABLE public_category(category_id INTEGER PRIMARY KEY, path TEXT NOT NULL) STRICT;
        INSERT INTO public_category VALUES (1, '上次发布');
    """)
    db.executemany("INSERT INTO staging_category VALUES (?, ?, ?)", [
        (1, None, "商城"), (11, 1, "运动"),
        (12, 11, "球鞋"), (2, 99, "丢失父级"),
        (3, 4, "互指 A"), (4, 3, "互指 B"), (5, 5, "自指"),
        (7, 3, "循环下游"), (20, 1, "潮玩"), (21, 20, "盲盒"), (22, 21, "系列"),
    ])

    def audit(limit):
        if not 1 <= limit <= 64:
            raise ValueError("max_depth must be between 1 and 64")
        return [row[:4] for row in db.execute(audit_sql, {"max_depth": limit})]

    def publish(limit):
        rows = audit(limit)
        if not rows:
            raise ValueError("empty catalog")
        failures = [row for row in rows if row[1] != "valid"]
        if failures:
            return failures
        db.execute("DELETE FROM public_category")
        db.executemany("INSERT INTO public_category VALUES (?, ?)",
                       [(category_id, path) for category_id, _, path, _ in rows])
        return []

    try:
        db.execute("INSERT INTO staging_category VALUES (NULL, NULL, '未编号')")
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("a missing category ID was synthesized")

    db.execute("SAVEPOINT empty_import")
    db.execute("DELETE FROM staging_category")
    try:
        publish(3)
    except ValueError as exc:
        assert str(exc) == "empty catalog"
    else:
        raise AssertionError("empty import replaced the public catalog")
    assert db.execute("SELECT * FROM public_category").fetchall() == [(1, "上次发布")]
    db.execute("ROLLBACK TO empty_import")
    db.execute("RELEASE empty_import")

    actual = audit(3)
    assert actual == [
        (1, "valid", "商城", 0),
        (2, "orphan", None, 0),
        (3, "cycle", None, 2),
        (4, "cycle", None, 2),
        (5, "cycle", None, 1),
        (7, "cycle", None, 3),
        (11, "valid", "商城 / 运动", 1),
        (12, "valid", "商城 / 运动 / 球鞋", 2),
        (20, "valid", "商城 / 潮玩", 1),
        (21, "valid", "商城 / 潮玩 / 盲盒", 2),
        (22, "valid", "商城 / 潮玩 / 盲盒 / 系列", 3),
    ], actual
    shallow = {row[0]: row for row in audit(2)}
    assert shallow[7] == (7, "depth_limit", None, 2), shallow[7]
    assert shallow[22] == (22, "depth_limit", None, 2), shallow[22]
    assert [row[0] for row in publish(3)] == [2, 3, 4, 5, 7]
    assert db.execute("SELECT * FROM public_category").fetchall() == [(1, "上次发布")]

    # Repair within the same staged fixture, then validate before replacing the public snapshot.
    db.execute("UPDATE staging_category SET parent_id = 1 WHERE category_id IN (2, 3, 5)")
    assert publish(2), "depth limit is still a publication blocker"
    assert db.execute("SELECT * FROM public_category").fetchall() == [(1, "上次发布")]
    assert not publish(3)
    result = db.execute("SELECT path FROM public_category WHERE category_id = 22").fetchone()
    assert result == ("商城 / 潮玩 / 盲盒 / 系列",), result
    assert db.execute("SELECT count(*) FROM public_category").fetchone() == (11,)
    print(f"PASS SQLite {sqlite3.sqlite_version}: 1 orphan, 4 cycle results; "
          "depth-limit rejected, last valid publish preserved, 11 categories after repair")
