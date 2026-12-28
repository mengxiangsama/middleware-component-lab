"""A date correction must not momentarily drop or double-count the order."""
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import duckdb

from snapshot import DayExport, EmptyApproval, move_order, publish


def verify(root):
    source, target = date(2026, 11, 24), date(2026, 11, 25)
    path = str(root / "move.duckdb")
    check = TestCase()
    state = "SELECT * FROM order_day_head ORDER BY business_day"
    with closing(duckdb.connect(path)) as db:
        db.execute("""CREATE TABLE export_rows(business_day DATE, revision BIGINT, order_id VARCHAR,
                    channel VARCHAR, amount_cents BIGINT)""")

        def export(name, day, rev, rows):
            file = root / (name + ".parquet")
            db.execute("DELETE FROM export_rows")
            for oid, cents in rows:
                db.execute("INSERT INTO export_rows VALUES (?, ?, ?, 'app', ?)", [day, rev, oid, cents])
            db.execute("COPY export_rows TO ? (FORMAT PARQUET)", [str(file)])
            return DayExport(day, rev, (file,), len(rows), sum(c for _, c in rows),
                             None if rows else EmptyApproval(day, rev))

        a, b = ("001", 700), ("002", 300)
        old = export("src", source, 1, [a])
        other = export("dst", target, 1, [b])
        for part in (old, other):
            publish(db, part.day, part.revision, part.files, part.rows, part.cents)
        empty = export("empty", source, 2, [])
        moved = export("moved", target, 2, [a, b])
        swap = export("swap", target, 2, [a, ("003", 300)])
        before = db.execute(state).fetchall()
        for candidate in (other, swap, export("lost", target, 2, [b])):
            check.assertRaises(ValueError, move_order, db, "001", empty, candidate)
            check.assertEqual(db.execute(state).fetchall(), before)
            check.assertEqual(db.execute("SELECT sum(amount_cents) FROM published").fetchone(), (1000,))
        print("partial replay, equal-total swap and missing order rolled back: 700+300")
        with closing(duckdb.connect(path)) as reader:
            reader.execute("BEGIN TRANSACTION")
            check.assertEqual(reader.execute(state).fetchall(), before)
            check.assertEqual(move_order(db, "001", empty, moved), "published")
            check.assertEqual(reader.execute(state).fetchall(), before)
            reader.execute("COMMIT")
            check.assertEqual(reader.execute(state).fetchall(), [(source, 2, 0, 0), (target, 2, 2, 1000)])
            print("reader snapshot=700+300 next transaction=0+1000")

    with closing(duckdb.connect(path)) as db:
        check.assertEqual(move_order(db, "001", empty, moved), "replay")
        check.assertRaises(ValueError, move_order, db, "002", empty, moved)
        check.assertRaises(ValueError, publish, db, source, 1, old.files, 1, 700)
        check.assertEqual(db.execute(state).fetchall(), [(source, 2, 0, 0), (target, 2, 2, 1000)])
        check.assertEqual(db.execute("SELECT business_day FROM published WHERE order_id='001'").fetchall(),
                          [(target,)])
        check.assertEqual(db.execute("SELECT count(*) FROM order_moves").fetchone(), (1,))
        print("reopened v2: 0+1000 order=001 copies=1 receipts=1 stale blocked", duckdb.__version__)


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        verify(Path(directory))
