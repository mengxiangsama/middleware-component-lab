from contextlib import closing
from pathlib import Path
import sqlite3
import unittest

HERE = Path(__file__).resolve().parent
SCHEMA = (HERE / "schema.sql").read_text(encoding="utf-8")
EXPORT = (HERE / "export.sql").read_text(encoding="utf-8")


def fixture():
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA)
    db.executemany("INSERT INTO shipment_status VALUES (?, ?, ?, ?, ?, ?)", [
        ("east", "P1", 2, 1000, "VOID", None),
        ("east", "P2", 2, 1000, "READY", "000022"),
        ("east", "P1", 1, 1000, "READY", "000011"),
        ("east", "P2", 1, 1000, "READY", "000021"),
        ("west", "P2", 3, 1000, "VOID", None),
        ("east", "P2", 3, 2000, "VOID", None),
    ])
    db.commit()
    return db


def export(db, account="east", cutoff=1000, sql=EXPORT):
    return db.execute(sql, {"account": account, "cutoff_ms": cutoff}).fetchall()


class ExportTest(unittest.TestCase):
    def test_bare_max_can_pick_either_revision(self):
        with closing(fixture()) as db:
            db.execute("""CREATE INDEX wrong_tie_order
                ON shipment_status(account, parcel, effective_ms DESC, revision ASC)""")
            template = """SELECT parcel, state, waybill, MAX(effective_ms)
                          FROM shipment_status INDEXED BY {}
                          WHERE account='east' AND effective_ms <= 1000
                          GROUP BY parcel ORDER BY parcel"""
            by_old = db.execute(template.format("wrong_tie_order")).fetchall()
            by_new = db.execute(template.format("shipment_status_latest")).fetchall()
            self.assertEqual(by_old, [
                ("P1", "READY", "000011", 1000), ("P2", "READY", "000021", 1000)
            ])
            self.assertEqual(by_new, [
                ("P1", "VOID", None, 1000), ("P2", "READY", "000022", 1000)
            ])
            self.assertEqual(export(db), [("P2", "000022", 2)])
            db.execute("DROP INDEX shipment_status_latest")
            self.assertEqual(export(db), [("P2", "000022", 2)])
            print(f"bare MAX under two scan orders: {by_old} / {by_new}")

    def test_filter_after_ranking_and_cutoff(self):
        with closing(fixture()) as db:
            early_filter = EXPORT.replace(
                "WHERE account = :account", "WHERE state = 'READY' AND account = :account"
            )
            self.assertEqual(export(db, sql=early_filter), [
                ("P1", "000011", 1), ("P2", "000022", 2)
            ])
            self.assertEqual(export(db), [("P2", "000022", 2)])
            self.assertEqual(export(db, cutoff=999), [])
            self.assertEqual(export(db, cutoff=2000), [])
            self.assertEqual(export(db, account="west"), [])
            print("1000ms: P2/000022 only; 2000ms: no rows; early filter revives P1")

    def test_duplicate_revision_is_not_replacement(self):
        with closing(fixture()) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO shipment_status VALUES "
                           "('east','P2',2,1000,'READY','changed')")
            db.rollback()
            self.assertEqual(export(db), [("P2", "000022", 2)])


if __name__ == "__main__":
    print(f"SQLite {sqlite3.sqlite_version}")
    unittest.main()
