"""Use two real writers on the same temporary SQLite file."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

from redeem import DDL, checkout


def connect(path):
    db = sqlite3.connect(path, timeout=0)
    db.execute("PRAGMA foreign_keys=ON")
    return db


class RedemptionTest(unittest.TestCase):
    def test_competing_orders(self):
        with TemporaryDirectory() as work:
            path = Path(work) / "shop.db"
            with closing(connect(path)) as first, closing(connect(path)) as other:
                first.executescript(DDL)
                with first:
                    first.executemany("INSERT INTO coupon VALUES (?, 'U', NULL)", [(c,) for c in "ABC"])
                    first.executemany("INSERT INTO quote VALUES (?, 'U', ?, 1)",
                                      [(key, json.dumps(value)) for key, value in quotes.items()])
                # Pause inside the first write transaction after assigning A.
                blocked = []

                def compete():
                    try:
                        checkout(other, "U", "two", "CB")
                    except sqlite3.OperationalError as error:
                        blocked.append(error.sqlite_errorcode)
                    return 0

                first.create_function("compete", 0, compete)
                first.execute("""CREATE TEMP TRIGGER race AFTER UPDATE ON coupon
                                  WHEN NEW.id='A' BEGIN SELECT compete(); END""")
                self.assertEqual(checkout(first, "U", "one", "AB"), 1029)
                self.assertEqual(blocked, [sqlite3.SQLITE_BUSY])
                self.assertFalse(other.in_transaction)
                # A test-only trigger observes the tentative assignment even though it rolls back.
                attempted = []
                other.create_function("observe", 1, attempted.append)
                other.execute("""CREATE TEMP TRIGGER observed AFTER UPDATE ON coupon
                                  BEGIN SELECT observe(NEW.id); END""")
                with self.assertRaisesRegex(ValueError, "coupon unavailable"):
                    checkout(other, "U", "two", "CB")
                self.assertEqual(attempted, ["C"])
                self.assertFalse(other.in_transaction)

            with closing(connect(path)) as db:
                self.assertEqual(checkout(db, "U", "one", "AB"), 1029)
                with self.assertRaisesRegex(ValueError, "order conflict"):
                    checkout(db, "U", "one", "CB")
                with self.assertRaisesRegex(ValueError, "unavailable quote"):
                    checkout(db, "U", "new", "AB")
                self.assertEqual(db.execute("SELECT id, used_by FROM coupon ORDER BY id").fetchall(),
                                 [("A", "one"), ("B", "one"), ("C", None)])
                self.assertEqual(db.execute("SELECT id, active FROM quote ORDER BY id").fetchall(),
                                 [("AB", 0), ("CB", 1)])
                rows = db.execute("SELECT id, due, steps FROM orders").fetchall()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0][:2], ("one", 1029))
                self.assertEqual(json.loads(rows[0][2]), quotes["AB"])
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                print("SQLITE_BUSY -> C rolled back on B conflict; AB=1029 replay=1029 orders=1")


if __name__ == "__main__":
    quotes = json.load(sys.stdin)
    unittest.main()
