from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

from backup_shipments import backup_to_new_file


class ShipmentBackupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "live.sqlite"
        self.writer = sqlite3.connect(self.source, isolation_level=None)
        self.addCleanup(self.writer.close)
        self.assertEqual(self.writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        self.writer.execute("PRAGMA wal_autocheckpoint=0")
        self.writer.executescript("""
            CREATE TABLE shipment (id TEXT PRIMARY KEY, freight_cents INTEGER NOT NULL);
            INSERT INTO shipment VALUES ('S-101', 120);
        """)
        self.assertEqual(self.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone(),
                         (0, 0, 0))

    def inspect(self, path):
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone(), ("ok",))
            return db.execute("SELECT id, freight_cents FROM shipment ORDER BY id").fetchall()

    def test_backup_copies_committed_wal_data_not_pending_write(self):
        first, second = self.root / "before.sqlite", self.root / "after.sqlite"
        main_only = self.root / "main-only.sqlite"
        self.writer.execute("INSERT INTO shipment VALUES ('S-102', 80)")
        self.assertGreater(self.source.with_suffix(".sqlite-wal").stat().st_size, 0)
        self.writer.execute("BEGIN IMMEDIATE")
        self.writer.execute("INSERT INTO shipment VALUES ('S-103', 160)")
        try:
            shutil.copyfile(self.source, main_only)
            backup_to_new_file(self.source, first)
            self.assertEqual(self.inspect(main_only), [("S-101", 120)])
            self.assertEqual(self.inspect(first), [("S-101", 120), ("S-102", 80)])
            self.assertTrue(self.writer.in_transaction)
            self.writer.execute("COMMIT")
        finally:
            if self.writer.in_transaction:
                self.writer.execute("ROLLBACK")
        backup_to_new_file(self.source, second)
        self.assertEqual(self.inspect(second), [("S-101", 120), ("S-102", 80), ("S-103", 160)])
        self.assertEqual(self.inspect(first), [("S-101", 120), ("S-102", 80)])

    def test_does_not_overwrite_existing_backup(self):
        protected = self.root / "previous.sqlite"
        protected.write_bytes(b"prior file")
        with self.assertRaises(FileExistsError):
            backup_to_new_file(self.source, protected)
        self.assertEqual(protected.read_bytes(), b"prior file")

    def test_does_not_create_empty_source_or_leave_failed_destination(self):
        missing, dest = self.root / "missing.sqlite", self.root / "out.sqlite"
        with self.assertRaises(sqlite3.OperationalError):
            backup_to_new_file(missing, dest)
        self.assertFalse(missing.exists())
        self.assertFalse(dest.exists())
