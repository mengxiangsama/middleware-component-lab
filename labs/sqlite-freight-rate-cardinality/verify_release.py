"""Isolated SQLite file: replay, stale generation, same-total error and atomic readback."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from freight import Rejected, SCHEMA, report
from release import RELEASE_SCHEMA, publish_release, published_release
from verify import CORRECT, FIXED, MANIFEST, OLD, SEED

PERIOD, CURRENCY = "2026-12", "CNY"
RATES_2 = (("east", "standard", 900), ("west", "pickup", 0), ("west", "standard", 400))
RATES_3 = (("east", "standard", 850), ("west", "pickup", 0), ("west", "standard", 450))
LATEST = [("east", "0007", "standard", 850), ("west", "0008", "pickup", 0),
          ("west", "0009", "standard", 450)]


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "statement.db"
        self.db = self.connect()
        self.assertEqual(self.db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        self.db.executescript(SCHEMA + RELEASE_SCHEMA + SEED + CORRECT)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=0)
        self.addCleanup(db.close)
        return db

    def publish(self, revision, rates, *, db=None, period=PERIOD, currency=CURRENCY):
        return publish_release(db or self.db, period, currency, revision, MANIFEST, rates)

    def baseline(self):
        # This is a fresh versioned file test. Do not delete rows to migrate production.
        self.db.execute("DELETE FROM published")
        self.assertEqual(self.publish(2, RATES_2), "published")

    def stage_v3(self):
        self.db.executescript("""BEGIN IMMEDIATE;
           UPDATE staged_rate SET cents = 850 WHERE account = 'east';
           UPDATE staged_rate SET cents = 450 WHERE account = 'west' AND service='standard';
           COMMIT;""")

    def stage_wrong_same_total(self):
        self.db.executescript("""BEGIN IMMEDIATE;
           UPDATE staged_rate SET cents = 840 WHERE account = 'east';
           UPDATE staged_rate SET cents = 460 WHERE account = 'west' AND service='standard';
           COMMIT;""")

    def rejected(self, stage, revision, rates, **kw):
        with self.assertRaises(Rejected) as error:
            self.publish(revision, rates, **kw)
        self.assertEqual(error.exception.stage, stage)
        return error.exception.details

    def current(self, db=None):
        return published_release(db or self.db)

    def test_same_total_is_not_same_prices_and_valid_revision_replaces(self):
        self.baseline()
        self.stage_wrong_same_total()
        self.assertEqual(self.db.execute("SELECT SUM(cents) FROM staged_rate").fetchone()[0], 1300)
        self.assertEqual(self.rejected("tariff_difference", 3, RATES_3),
                         [("east", "0007", "standard", 840, 850),
                          ("west", "0009", "standard", 460, 450)])
        self.assertEqual(self.current(), ((PERIOD, CURRENCY, 2), FIXED))
        self.stage_v3()
        self.assertEqual(self.publish(3, RATES_3), "published")
        self.assertEqual(self.current(), ((PERIOD, CURRENCY, 3), LATEST))

    def test_older_retry_cannot_publish_and_same_version_replay_has_no_writes(self):
        self.baseline()
        stale = self.connect()
        self.stage_v3()
        self.assertEqual(self.publish(3, RATES_3), "published")
        self.stage_wrong_same_total()
        self.assertEqual(self.rejected("stale_revision", 2, RATES_2, db=stale), 3)
        changed = self.db.total_changes
        self.assertEqual(self.publish(3, reversed(RATES_3)), "replayed")
        self.assertEqual(self.db.total_changes, changed)
        self.rejected("revision_conflict", 3, RATES_2)
        self.assertEqual(self.current(), ((PERIOD, CURRENCY, 3), LATEST))

    def test_previous_reader_snapshot_and_new_reader_match_their_labels(self):
        self.baseline()
        old_reader = self.connect()
        old_reader.execute("BEGIN")
        self.assertEqual(self.current(old_reader), ((PERIOD, CURRENCY, 2), FIXED))
        self.stage_v3()
        self.publish(3, RATES_3)
        self.assertEqual(self.current(old_reader), ((PERIOD, CURRENCY, 2), FIXED))
        self.assertEqual(self.current(self.connect()), ((PERIOD, CURRENCY, 3), LATEST))
        old_reader.execute("COMMIT")
        self.assertEqual(self.current(old_reader), ((PERIOD, CURRENCY, 3), LATEST))

    def check_silent_trigger(self, clause):
        self.baseline()
        self.stage_v3()
        self.db.execute("CREATE TEMP TRIGGER drift " + clause)
        self.rejected("publication_mismatch", 3, RATES_3)
        self.assertFalse(self.db.in_transaction)
        reader = self.connect()
        self.assertEqual(self.current(reader), ((PERIOD, CURRENCY, 2), FIXED))
        self.db.execute("DROP TRIGGER temp.drift")
        self.assertEqual(self.publish(3, RATES_3), "published")
        self.assertEqual(self.publish(3, RATES_3), "replayed")
        self.assertEqual(self.current(reader), ((PERIOD, CURRENCY, 3), LATEST))

    def test_silently_skipped_revision(self):
        self.check_silent_trigger("""BEFORE UPDATE ON main.freight_head
            BEGIN SELECT RAISE(IGNORE); END""")

    def test_after_revision_trigger_redistributes_same_total(self):
        self.check_silent_trigger("""AFTER UPDATE ON main.freight_head
            BEGIN
                UPDATE published SET cents=840 WHERE account='east';
                UPDATE published SET cents=460 WHERE account='west' AND service='standard';
            END""")

    def test_metadata_write_failure_rolls_back_rows_and_can_retry(self):
        self.baseline()
        self.stage_v3()
        self.db.execute("""CREATE TEMP TRIGGER reject_head BEFORE UPDATE ON main.freight_head
                           BEGIN SELECT RAISE(ABORT, 'head unavailable'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "head unavailable"):
            self.publish(3, RATES_3)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.current(self.connect()), ((PERIOD, CURRENCY, 2), FIXED))
        self.db.execute("DROP TRIGGER temp.reject_head")
        self.assertEqual(self.publish(3, RATES_3), "published")
        self.assertEqual(self.current(), ((PERIOD, CURRENCY, 3), LATEST))

    def test_scope_incomplete_approval_and_legacy_are_not_guessed(self):
        self.rejected("legacy", 2, RATES_2)
        self.assertEqual(report(self.db), OLD)
        self.baseline()
        self.rejected("scope", 3, RATES_3, period="2027-01")
        self.rejected("scope", 3, RATES_3, currency="JPY")
        self.rejected("approval", 3, RATES_3[:-1])
        self.rejected("approval", 3, RATES_3 + RATES_3[:1])
        self.assertEqual(self.current(), ((PERIOD, CURRENCY, 2), FIXED))

    def test_writer_contention_requires_recheck_after_new_version(self):
        self.baseline()
        old = self.connect()
        self.stage_v3()
        busy = []

        def concurrent_old():
            try:
                self.publish(2, RATES_2, db=old)
            except sqlite3.OperationalError as e:
                busy.append(e.sqlite_errorcode)
            return 0

        self.db.create_function("try_old", 0, concurrent_old)
        self.db.execute("""CREATE TEMP TRIGGER while_publishing BEFORE UPDATE ON main.freight_head
                           BEGIN SELECT try_old(); END""")
        self.assertEqual(self.publish(3, RATES_3), "published")
        self.assertEqual(busy, [sqlite3.SQLITE_BUSY])
        # A delayed import can stage a self-consistent v2; that still cannot replace v3.
        old.executescript("""BEGIN IMMEDIATE;
            UPDATE staged_rate SET cents = 900 WHERE account = 'east';
            UPDATE staged_rate SET cents = 400 WHERE account = 'west' AND service='standard';
            COMMIT;""")
        self.rejected("stale_revision", 2, RATES_2, db=old)
        self.assertEqual(self.current(old), ((PERIOD, CURRENCY, 3), LATEST))


if __name__ == "__main__":
    print(f"SQLite {sqlite3.sqlite_version}", flush=True)
    unittest.main(verbosity=2)
