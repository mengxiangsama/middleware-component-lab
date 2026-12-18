"""The importer acknowledges a complete batch, never a released inner savepoint."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from shipments import SCHEMA, connect


class TestReceiptBoundary(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="shipment-release-")
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "dispatch.db"
        self.writer = connect(path)
        self.addCleanup(self.writer.close)
        self.writer.executescript(SCHEMA + """
            CREATE TABLE import_receipt (
                batch TEXT PRIMARY KEY NOT NULL,
                package_count INTEGER NOT NULL
            );
        """)
        self.reader = connect(path)
        self.addCleanup(self.reader.close)

    def counts(self, connection):
        return tuple(connection.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                     for t in ("shipment", "package", "import_receipt"))

    def stage(self, batch):
        self.writer.execute("SAVEPOINT page")
        self.writer.execute("INSERT INTO package VALUES (501,101)")
        self.writer.execute("INSERT INTO import_receipt VALUES (?,1)", (batch,))
        self.writer.execute("RELEASE page")

    def test_inner_release_then_failed_commit_does_not_publish(self):
        self.writer.execute("BEGIN")
        self.stage("import-7")
        self.assertEqual(self.counts(self.writer), (0, 1, 1))
        self.assertEqual(self.counts(self.reader), (0, 0, 0))
        # An acknowledgement based on successful stage() here would be false.
        with self.assertRaises(sqlite3.IntegrityError) as error:
            self.writer.execute("COMMIT")
        self.assertIn("FOREIGN KEY", str(error.exception))
        self.assertTrue(self.writer.in_transaction)
        self.writer.execute("ROLLBACK")
        self.assertEqual(self.counts(self.reader), (0, 0, 0))

        # Retry the same batch only after the earlier transaction was rolled back.
        self.writer.execute("BEGIN")
        try:
            self.stage("import-7")
            self.writer.execute("INSERT INTO shipment VALUES (101)")
            self.assertEqual(self.counts(self.reader), (0, 0, 0))
            self.writer.execute("COMMIT")
        except BaseException:
            if self.writer.in_transaction:
                self.writer.execute("ROLLBACK")
            raise

        self.assertEqual(self.reader.execute(
            "SELECT batch,package_count FROM import_receipt").fetchall(), [("import-7", 1)])
        self.assertEqual(self.reader.execute(
            "SELECT shipment.id, package.id FROM shipment JOIN package ON shipment.id=package.shipment_id"
        ).fetchall(), [(101, 501)])
        self.assertEqual(self.reader.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_outermost_savepoint_release_checks_deferred_fk(self):
        with self.assertRaises(sqlite3.IntegrityError):
            # No explicit BEGIN, so RELEASE page is the commit boundary.
            self.stage("import-8")
        self.assertTrue(self.writer.in_transaction)
        self.assertEqual(self.counts(self.reader), (0, 0, 0))
        self.writer.execute("ROLLBACK")
        self.assertEqual(self.counts(self.reader), (0, 0, 0))
