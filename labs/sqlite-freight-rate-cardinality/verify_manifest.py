"""Run with python3 -B verify_manifest.py. Every case gets a private file database."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from freight import REVIEW, SCHEMA, Rejected, replace_report, report
from verify import CORRECT, FIXED, MANIFEST, OLD, SEED


def connect(path):
    return sqlite3.connect(path, isolation_level=None, timeout=0)


def interrupt(path, point):
    # Exit without normal Python unwinding. Parent owns the temporary directory.
    db = connect(path)
    if point == "during":
        db.create_function("interrupt_write", 0, lambda: os._exit(71))
        db.execute("""CREATE TEMP TRIGGER interrupt_second BEFORE INSERT ON main.published
                      WHEN NEW.tracking='0008' BEGIN SELECT interrupt_write(); END""")
    replace_report(db, MANIFEST)
    os._exit(72)


class FreightClose(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "freight.db"
        self.db = self.connection()
        self.db.executescript(SCHEMA + SEED + CORRECT)

    def connection(self):
        db = connect(self.path)
        self.addCleanup(db.close)
        return db

    def rejected(self, stage, expected=MANIFEST):
        before = report(self.db)
        with self.assertRaises(Rejected) as exc:
            replace_report(self.db, expected)
        self.assertEqual(exc.exception.stage, stage)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(report(self.db), before)
        self.assertIsNone(self.db.execute(
            "SELECT name FROM sqlite_temp_master WHERE name='freight_manifest'").fetchone())
        return exc.exception.details

    def test_lost_free_ticket_and_empty_batch_preserve_previous_release(self):
        self.db.execute("DELETE FROM shipment WHERE tracking='0008'")
        rows = self.db.execute(REVIEW).fetchall()
        self.assertEqual([r[3] for r in rows], [1, 1])
        self.assertEqual(sum(r[4] for r in rows), 1300)
        self.assertEqual(self.rejected("coverage"), [("missing", "west", "0008", "pickup")])
        self.db.execute("DELETE FROM shipment")
        self.assertEqual(len(self.rejected("coverage")), 3)
        self.rejected("manifest", [])
        self.assertEqual(report(self.db), OLD)
        self.db.executemany("INSERT INTO shipment VALUES (?, ?, ?)", reversed(MANIFEST))
        replace_report(self.db, MANIFEST)
        self.assertEqual(report(self.db), FIXED)

    def test_equal_count_equal_total_but_pickup_on_wrong_ticket(self):
        self.db.execute("""UPDATE shipment SET service=CASE tracking
                           WHEN '0009' THEN 'pickup' ELSE 'standard' END WHERE account='west'""")
        rows = self.db.execute(REVIEW).fetchall()
        self.assertEqual([(r[3], r[4]) for r in rows], [(1, 900), (1, 400), (1, 0)])
        self.assertEqual(self.rejected("coverage"), [
            ("missing", "west", "0008", "pickup"), ("missing", "west", "0009", "standard"),
            ("unexpected", "west", "0008", "standard"), ("unexpected", "west", "0009", "pickup")])
        self.assertEqual(report(self.db), OLD)

    def test_extra_zero_and_duplicate_not_hidden_by_set_comparison(self):
        self.db.execute("INSERT INTO shipment VALUES ('west','0999','pickup')")
        self.assertEqual(self.rejected("coverage"), [("unexpected", "west", "0999", "pickup")])
        self.db.execute("UPDATE shipment SET tracking='0008' WHERE tracking='0999'")
        self.assertEqual(self.rejected("coverage"), [("duplicate", "west", "0008", None)])

    def test_manifest_cannot_assign_two_services_or_coerce_ids(self):
        for bad in [("west", "0008", "pickup"), ("west", "0008", "standard"),
                    ("west", 8, "pickup"), ("west", " 8", "pickup"),
                    ("", "8", "pickup"), ("west", "8", None), "abc"]:
            with self.subTest(bad=bad):
                self.rejected("manifest", MANIFEST + (bad,))
        self.db.execute("INSERT INTO shipment VALUES ('west',8,'pickup')")
        self.rejected("coverage", MANIFEST + (("west", "8", "pickup"),))

    def test_account_and_exact_text_tracking_are_the_key(self):
        extra = (("west", "0007", "standard"), ("east", "7", "standard"))
        self.db.executemany("INSERT INTO shipment VALUES (?, ?, ?)", extra)
        correct = sorted(FIXED + [("west", "0007", "standard", 400), ("east", "7", "standard", 900)])
        for expected in [MANIFEST + extra, reversed(MANIFEST + extra)]:
            replace_report(self.db, expected)
            self.assertEqual(report(self.db), correct)
        self.db.execute("DELETE FROM shipment WHERE account='west' AND tracking='0007'")
        self.assertEqual(self.rejected("coverage", MANIFEST + extra),
                         [("missing", "west", "0007", "standard")])

    def test_duplicate_identical_rate_and_missing_rate(self):
        self.db.execute("INSERT INTO staged_rate VALUES (5,'west','pickup',0)")
        self.db.execute("DELETE FROM staged_rate WHERE line_id=4")
        self.assertEqual(self.rejected("rates"), [("west", "0008", 2), ("west", "0009", 0)])

    def test_silently_skipped_write_also_rolls_back(self):
        self.db.execute("""CREATE TRIGGER skip BEFORE INSERT ON published
                           WHEN NEW.tracking='0008' BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaisesRegex(RuntimeError, "published rows differ"):
            replace_report(self.db, MANIFEST)
        self.assertEqual(report(self.db), OLD)
        self.db.execute("DROP TRIGGER skip")
        replace_report(self.db, MANIFEST)
        self.assertEqual(report(self.db), FIXED)

    def test_numeric_rate_keys_are_not_silently_turned_into_text(self):
        for account, service in [(7, "pickup"), ("west", 7)]:
            with self.subTest(account=account, service=service):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.db.execute("INSERT INTO staged_rate VALUES (5, ?, ?, 0)", (account, service))
        self.assertEqual(report(self.db), OLD)

    def test_reader_holds_commit_busy_then_same_connection_retries(self):
        self.assertEqual(self.db.execute("PRAGMA journal_mode=DELETE").fetchone(), ("delete",))
        reader = self.connection()
        reader.execute("BEGIN")
        self.assertEqual(report(reader), OLD)
        trace = []
        self.db.set_trace_callback(trace.append)
        with self.assertRaises(sqlite3.OperationalError) as exc:
            replace_report(self.db, MANIFEST)
        self.db.set_trace_callback(None)
        self.assertEqual(exc.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertEqual(trace[-2:], ["COMMIT", "ROLLBACK"])
        self.assertFalse(self.db.in_transaction)
        self.assertIsNone(self.db.execute(
            "SELECT name FROM sqlite_temp_master WHERE name='freight_manifest'").fetchone())
        self.assertEqual(report(reader), OLD)
        reader.execute("COMMIT")
        self.assertEqual(report(self.db), OLD)
        replace_report(self.db, MANIFEST)
        self.assertEqual(report(reader), FIXED)

    def test_busy_then_recheck_changed_input(self):
        editor = self.connection()
        editor.execute("BEGIN IMMEDIATE")
        editor.execute("DELETE FROM shipment WHERE tracking='0008'")
        with self.assertRaises(sqlite3.OperationalError) as exc:
            replace_report(self.db, MANIFEST)
        self.assertEqual(exc.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertEqual(report(self.db), OLD)
        editor.execute("COMMIT")
        self.rejected("coverage")
        editor.execute("INSERT INTO shipment VALUES ('west','0008','pickup')")
        replace_report(self.db, MANIFEST)
        self.assertEqual(report(editor), FIXED)

    def test_read_old_and_block_competing_write_before_review_and_during_replace(self):
        editor = self.connection()
        events = []

        def compete(sql):
            if sql.strip().startswith("WITH missing AS"):
                phase = "review"
            elif sql.startswith("INSERT INTO main.published") and len(events) == 1:
                phase = "replace"
            else:
                return
            visible = report(editor)
            try:
                editor.execute("DELETE FROM shipment WHERE tracking='0008'")
            except sqlite3.OperationalError as exc:
                events.append((phase, exc.sqlite_errorcode, visible))

        self.db.set_trace_callback(compete)
        replace_report(self.db, MANIFEST)
        self.assertEqual(events, [("review", sqlite3.SQLITE_BUSY, OLD),
                                  ("replace", sqlite3.SQLITE_BUSY, OLD)])
        self.assertEqual(report(editor), FIXED)

    def test_interrupted_writer_and_lost_ack_reopen_and_replay(self):
        self.db.close()
        for point, status, visible in [("during", 71, OLD), ("after", 72, FIXED)]:
            flags = ["-O"] if sys.flags.optimize else []
            child = subprocess.run([sys.executable, "-B", *flags, __file__, "--child",
                                    str(self.path), point], timeout=10, check=False)
            self.assertEqual(child.returncode, status)
            reopened = self.connection()
            self.assertEqual(reopened.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(report(reopened), visible)
            reopened.close()
        recovered = self.connection()
        replace_report(recovered, MANIFEST)
        self.assertEqual(report(recovered), FIXED)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--child":
        interrupt(sys.argv[2], sys.argv[3])
    else:
        unittest.main(verbosity=2)
