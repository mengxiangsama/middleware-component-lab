"""Exchange equal-valued orders without hiding a different exchange."""
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import duckdb

from snapshot import DayExport, EmptyApproval, move_order, move_orders, publish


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

        a, b, c, d = [(key, 300) for key in ("001", "002", "003", "004")]
        first = export("first", source, 1, [a, b])
        second = export("second", target, 1, [c, d])
        for part in (first, second):
            publish(db, part.day, part.revision, part.files, part.rows, part.cents)
        left = export("left", source, 2, [b, c])
        right = export("right", target, 2, [a, d])
        wrong_left = export("wrong_left", source, 2, [a, d])
        wrong_right = export("wrong_right", target, 2, [b, c])
        ids = "SELECT business_day, order_id FROM published ORDER BY business_day, order_id"
        before = db.execute(ids).fetchall()
        heads = db.execute(state).fetchall()
        for x, y, f, r in [(wrong_left, wrong_right, ["001"], ["003"]),
                           (left, second, ["001"], ["003"]),
                           (left, right, ["001"], ["001"]),
                           (left, right, ["003"], ["001"]),
                           (left, right, ["001"], ["missing"])]:
            check.assertRaises(ValueError, move_orders, db, x, y, f, r)
            check.assertEqual(db.execute(ids).fetchall(), before)
            check.assertEqual(db.execute(state).fetchall(), heads)
        with closing(duckdb.connect(path)) as reader:
            reader.execute("BEGIN")
            check.assertEqual(reader.execute(ids).fetchall(), before)
            check.assertEqual(move_orders(db, left, right, ["001"], ["003"]), "published")
            check.assertEqual(reader.execute(ids).fetchall(), before)
            reader.execute("COMMIT")
            check.assertEqual(reader.execute(ids).fetchall(),
                              [(source, "002"), (source, "003"), (target, "001"), (target, "004")])
        print("600+600 wrong swap rejected, reader 001,002|003,004 -> 002,003|001,004")

    with closing(duckdb.connect(path)) as db:
        check.assertEqual(move_orders(db, right, left, ["003"], ["001"]), "replay")
        check.assertRaises(ValueError, move_order, db, "001", left, right)
        check.assertEqual(db.execute("SELECT count(*) FROM order_moves").fetchone(), (2,))
        check.assertEqual(db.execute(state).fetchall(), [(source, 2, 2, 600), (target, 2, 2, 600)])
        print("reopen replay=ok subset=rejected receipts=2 totals=600+600")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        verify(Path(directory))
