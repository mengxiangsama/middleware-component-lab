from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from handoff_backup import backup_handoff, manifest


class HandoffBackup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.live = self.root / "live.sqlite"
        self.writer = sqlite3.connect(self.live, isolation_level=None)
        self.addCleanup(self.writer.close)
        self.assertEqual(self.writer.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        self.writer.executescript("""
            CREATE TABLE shipment (id TEXT PRIMARY KEY, freight_cents INTEGER NOT NULL);
            CREATE TABLE handoff_state (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL);
            INSERT INTO handoff_state VALUES (1, 7);
            INSERT INTO shipment VALUES ('000021', 120), ('000042', 80);
            CREATE TABLE filler (padding BLOB);
            INSERT INTO filler VALUES (zeroblob(131072));
        """)

    def revise_during_first_step(self, status, remaining, total):
        if not self.modified and status == sqlite3.SQLITE_OK and 0 < remaining < total:
            self.writer.executescript("""
                BEGIN IMMEDIATE;
                DELETE FROM shipment WHERE id='000042';
                INSERT INTO shipment VALUES ('000088', 80);
                UPDATE handoff_state SET revision=8;
                COMMIT;
            """)
            self.modified = True

    def inspect(self, path):
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone(), ("ok",))
            return manifest(db), db.execute("SELECT id FROM shipment ORDER BY id").fetchall()

    def test_unpinned_incremental_copy_can_move_past_manifest(self):
        self.modified = False
        checked = manifest(self.writer)
        target = self.root / "moving.sqlite"
        with (closing(sqlite3.connect(self.live)) as source,
              closing(sqlite3.connect(target)) as copy):
            source.backup(copy, pages=2, progress=self.revise_during_first_step)
        self.assertTrue(self.modified)
        copied, ids = self.inspect(target)
        self.assertEqual((checked["count"], checked["freight_cents"]), (2, 200))
        self.assertEqual((copied["count"], copied["freight_cents"]), (2, 200))
        self.assertEqual((checked["revision"], copied["revision"]), (7, 8))
        self.assertNotEqual(checked["shipment_sha256"], copied["shipment_sha256"])
        self.assertEqual(ids, [("000021",), ("000088",)])

    def test_pinned_backup_keeps_original_manifest_despite_commit(self):
        self.modified = False
        checked = manifest(self.writer)
        target = self.root / "fixed.sqlite"
        self.assertEqual(backup_handoff(self.live, target, 7,
                                       progress=self.revise_during_first_step), checked)
        self.assertTrue(self.modified)
        self.assertEqual(self.inspect(target), (checked, [("000021",), ("000042",)]))
        current = manifest(self.writer)
        self.assertEqual(current["revision"], 8)
        self.assertNotEqual(current["shipment_sha256"], checked["shipment_sha256"])

        stale = self.root / "stale.sqlite"
        with self.assertRaisesRegex(ValueError, "no longer current"):
            backup_handoff(self.live, stale, 7)
        self.assertFalse(stale.exists())
        fresh = self.root / "fresh.sqlite"
        self.assertEqual(backup_handoff(self.live, fresh, 8), current)
        self.assertEqual(self.inspect(fresh)[1], [("000021",), ("000088",)])

    def test_interrupted_copy_has_no_approved_file_and_prior_copy_is_protected(self):
        target = self.root / "candidate.sqlite"

        def fail_after_step(status, remaining, total):
            if status == sqlite3.SQLITE_OK and remaining > 0:
                raise TimeoutError("simulated budget reached")

        with self.assertRaises(TimeoutError):
            backup_handoff(self.live, target, 7, progress=fail_after_step)
        self.assertFalse(target.exists())
        target.write_bytes(b"prior file")
        with self.assertRaises(FileExistsError):
            backup_handoff(self.live, target, 7)
        self.assertEqual(target.read_bytes(), b"prior file")
