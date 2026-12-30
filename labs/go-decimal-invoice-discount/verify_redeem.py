"""Use two real writers on the same temporary SQLite file."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from redeem import DDL, checkout, finalize


def connect(path):
    db = sqlite3.connect(path, timeout=0)
    db.execute("PRAGMA foreign_keys=ON")
    return db


CHILD = """
import os, sys
from verify_redeem import connect, checkout

db = connect(sys.argv[1])
if sys.argv[2] == "before":
    db.create_function("stop_now", 0, lambda: os._exit(71))
    db.execute("CREATE TEMP TRIGGER stop_a AFTER UPDATE ON coupon WHEN NEW.id='A' "
               "BEGIN SELECT stop_now(); END")
amount = checkout(db, "U", "one", "AB")
os._exit(72 if amount == 1029 else 73)
"""


class RedemptionTest(unittest.TestCase):
    def test_final_outcome(self):
        with TemporaryDirectory() as work:
            path = Path(work) / "outcome.db"
            with closing(connect(path)) as db:
                db.executescript(DDL)
                with db:
                    db.executemany("INSERT INTO coupon VALUES (?, 'U', NULL)", [("A",), ("B",), ("C",)])
                    db.executemany("INSERT INTO quote VALUES (?, 'U', ?, 1)",
                                   [(key, json.dumps(quotes[key])) for key in ("AB", "CB")])
                self.assertEqual(checkout(db, "U", "one", "AB"), 1029)
                close = ("U", "one", "AB", "closure1", "CLOSED_UNPAID")
                with self.assertRaisesRegex(ValueError, "unconfirmed"):
                    finalize(db, *close[:-1], "UNKNOWN")
                db.execute("""CREATE TEMP TRIGGER fail_b BEFORE UPDATE ON coupon
                              WHEN OLD.id='B' AND NEW.used_by IS NULL
                              BEGIN SELECT RAISE(ABORT,'release blocked'); END""")
                with self.assertRaisesRegex(sqlite3.IntegrityError, "release blocked"):
                    finalize(db, *close)
                self.assertEqual(db.execute("SELECT count(*) FROM outcome").fetchone(), (0,))
                self.assertEqual(checkout(db, "U", "one", "AB"), 1029)
                db.execute("DROP TRIGGER fail_b")
                with closing(connect(path)) as second:
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        with self.assertRaises(sqlite3.OperationalError) as busy:
                            finalize(second, *close)
                        self.assertEqual(busy.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
                    finally:
                        db.rollback()
                self.assertEqual(finalize(db, *close), "CLOSED_UNPAID")
                self.assertEqual(db.execute("SELECT count(*) FROM coupon WHERE used_by IS NOT NULL")
                                 .fetchone(), (0,))
                self.assertEqual(checkout(db, "U", "two", "CB"), 1029)
                paid = ("U", "two", "CB", "payment2", "PAID")
                self.assertEqual(finalize(db, *paid), "PAID")

            with closing(connect(path)) as db:
                self.assertEqual(finalize(db, *close), "replay")
                self.assertEqual(finalize(db, *paid), "replay")
                with self.assertRaisesRegex(ValueError, "already closed"):
                    checkout(db, "U", "one", "AB")
                with self.assertRaisesRegex(ValueError, "outcome conflict"):
                    finalize(db, "U", "one", "AB", "late", "PAID")
                with self.assertRaisesRegex(ValueError, "outcome conflict"):
                    finalize(db, "U", "two", "CB", "late2", "CLOSED_UNPAID")
                self.assertEqual(db.execute("SELECT id, used_by FROM coupon ORDER BY id").fetchall(),
                                 [("A", None), ("B", "two"), ("C", "two")])
                self.assertEqual(db.execute("SELECT sum(active) FROM quote").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM outcome").fetchone(), (2,))
                print("unknown blocked; B failure rolled back A; busy retry released AB")
                print("old closure replay: A free, B+C held by paid order two, active quotes=0")

    def test_interrupted_checkout(self):
        for stage, code in (("before", 71), ("after", 72)):
            with self.subTest(stage=stage), TemporaryDirectory() as work:
                path = Path(work) / "shop.db"
                with closing(connect(path)) as db, db:
                    db.executescript(DDL)
                    db.executemany("INSERT INTO coupon VALUES (?, 'U', NULL)", [("A",), ("B",)])
                    db.execute("INSERT INTO quote VALUES ('AB','U',?,1)", (json.dumps(quotes["AB"]),))
                child = subprocess.run([sys.executable, "-B", "-c", CHILD, str(path), stage],
                                       cwd=Path(__file__).resolve().parent, timeout=10)
                self.assertEqual(child.returncode, code)

                def state(db):
                    return (db.execute("SELECT id, due FROM orders").fetchall(),
                            db.execute("SELECT active FROM quote").fetchone()[0],
                            db.execute("SELECT id, used_by FROM coupon ORDER BY id").fetchall())

                paid = ([("one", 1029)], 0, [("A", "one"), ("B", "one")])
                empty = ([], 1, [("A", None), ("B", None)])
                with closing(connect(path)) as db:
                    self.assertEqual(state(db), empty if stage == "before" else paid)
                    for _ in range(2):
                        self.assertEqual(checkout(db, "U", "one", "AB"), 1029)
                        self.assertEqual(state(db), paid)
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                    print(f"{stage} exit={code} retry=1029 replay=1029 orders=1 coupons=2")

                    # Independent recovery faults, never produced by either clean reopen above.
                    for sql in ("UPDATE coupon SET used_by=NULL WHERE id='B'",
                                "UPDATE coupon SET owner='V' WHERE id='A'",
                                "UPDATE orders SET due=1",
                                "UPDATE orders SET steps='[]'",
                                "UPDATE quote SET active=1",
                                "INSERT INTO coupon VALUES('C','U','one')"):
                        with closing(connect(":memory:")) as copy:
                            db.backup(copy)
                            with copy:
                                copy.execute(sql)
                            broken = list(copy.iterdump())
                            with self.assertRaisesRegex(ValueError, "checkout receipt mismatch"):
                                checkout(copy, "U", "one", "AB")
                            self.assertEqual(list(copy.iterdump()), broken)
                    self.assertEqual(checkout(db, "U", "one", "AB"), 1029)
                    print(f"{stage} recovery faults=6 blocked; original replay=1029")

    @unittest.skipUnless(hasattr(sqlite3, "LEGACY_TRANSACTION_CONTROL"), "Python 3.12+")
    def test_transaction_mode(self):
        with TemporaryDirectory() as work:
            path = Path(work) / "mode.db"
            with closing(connect(path)) as db:
                db.executescript(DDL)
                with db:
                    db.executemany("INSERT INTO coupon VALUES (?, 'U', NULL)", [("A",), ("B",)])
                    db.execute("INSERT INTO quote VALUES ('AB','U',?,1)", (json.dumps(quotes["AB"]),))

            with closing(sqlite3.connect(path, autocommit=True)) as wrong:
                wrong.execute("PRAGMA foreign_keys=ON")
                try:
                    amount = checkout(wrong, "U", "one", "AB")
                except ValueError as error:
                    self.assertIn("idle transactional connection", str(error))
                    self.assertFalse(wrong.in_transaction)
                    self.assertEqual(wrong.execute("SELECT count(*) FROM orders").fetchone(), (0,))
                else:
                    self.assertTrue(wrong.in_transaction)
                    wrong.close()
                    with closing(connect(path)) as reader:
                        self.assertEqual(reader.execute("SELECT count(*) FROM orders").fetchone(), (0,))
                    self.fail(f"returned {amount} but close lost order")

            with closing(connect(path)) as db:
                self.assertEqual(db.execute("SELECT active FROM quote").fetchone(), (1,))
                self.assertEqual(db.execute("SELECT count(used_by) FROM coupon").fetchone(), (0,))
                self.assertEqual(checkout(db, "U", "one", "AB"), 1029)
            with closing(connect(path)) as reader:
                self.assertEqual(checkout(reader, "U", "one", "AB"), 1029)
                self.assertEqual(reader.execute("SELECT id, due FROM orders").fetchall(), [("one", 1029)])
                self.assertEqual(reader.execute("SELECT count(*) FROM coupon WHERE used_by='one'").fetchone(), (2,))
                print("autocommit refused before write; retry=1029 replay=1029 orders=1 coupons=2")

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
