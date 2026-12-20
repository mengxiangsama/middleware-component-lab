from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")

INSERT = """INSERT INTO staged_parcel(account, request_id, parcel, units)
            VALUES (?, ?, ?, ?) ON CONFLICT(account, request_id) DO NOTHING"""


class ContentConflict(ValueError):
    pass


def import_batch(db, account, rows):
    with db:
        db.execute("BEGIN IMMEDIATE")
        added = 0
        for request_id, parcel, units in rows:
            cur = db.execute(INSERT, (account, request_id, parcel, units))
            if cur.rowcount == 1:
                added += 1
            else:
                saved = db.execute("""SELECT parcel, units FROM staged_parcel
                    WHERE account=? AND request_id=?""", (account, request_id)).fetchone()
                if saved != (parcel, units):
                    raise ContentConflict(request_id)
    return added


def records(db):
    return db.execute("""SELECT account, request_id, parcel, units
                          FROM staged_parcel ORDER BY account, request_id""").fetchall()


class ReplayTest(unittest.TestCase):
    def test_ignore_can_report_success_with_only_half_of_a_batch(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(SCHEMA)
            with db:
                db.executemany("INSERT OR IGNORE INTO staged_parcel VALUES (?, ?, ?, ?)",
                    [("east", "R1", "P1", 2), ("east", "R2", "P2", 0)])
            self.assertEqual(records(db), [("east", "R1", "P1", 2)])
            print("legacy IGNORE committed 1 of 2 rows without an error")

    def test_targeted_conflict_and_fresh_observer(self):
        with TemporaryDirectory() as temp:
            file = Path(temp) / "stage.db"
            with closing(sqlite3.connect(file)) as db, closing(sqlite3.connect(file)) as obs:
                db.executescript(SCHEMA)
                with self.assertRaises(sqlite3.IntegrityError) as bad_units:
                    import_batch(db, "east", [("R1", "P1", 2), ("R2", "P2", 0)])
                self.assertEqual(bad_units.exception.sqlite_errorname, "SQLITE_CONSTRAINT_CHECK")
                self.assertEqual(records(obs), [])
                good = [("R1", "P1", 2), ("R2", "P2", 3)]
                self.assertEqual(import_batch(db, "east", good), 2)
                self.assertEqual(import_batch(db, "east", good), 0)
                with self.assertRaises(ContentConflict):
                    import_batch(db, "east", [("R3", "P3", 4), ("R2", "P2", 9)])
                with self.assertRaises(sqlite3.IntegrityError) as wrong_unique:
                    import_batch(db, "east", [("R3", "P3", 4), ("R4", "P1", 2)])
                self.assertEqual(wrong_unique.exception.sqlite_errorname, "SQLITE_CONSTRAINT_UNIQUE")
                self.assertEqual(records(obs), [("east", "R1", "P1", 2), ("east", "R2", "P2", 3)])
                self.assertEqual(import_batch(db, "west", [("R1", "P1", 1)]), 1)
                self.assertEqual(len(records(obs)), 3)
            print("bad batch committed 0; corrected 2; identical replay 0; changed content and second uniqueness preserve original")


if __name__ == "__main__":
    print(f"SQLite {sqlite3.sqlite_version}")
    unittest.main()
