"""Two actual upload entrances with SQLite archival in between."""
from pathlib import Path
import sqlite3
import unittest

from archive_cancel import archive_cancel
from verify_cancel import CancelFixture

HERE = Path(__file__).resolve().parent


class ArchiveTest(CancelFixture):
    def test_archive_preserves_cancel_and_both_write_guards(self):
        key = ("vendor-A", "out-17")
        self.migrate()
        with self.listen():
            version = self.start()
            cancelled = self.request("DELETE", 200, version)
            self.assertEqual(cancelled["state"], "CANCELLED")

        self.db.executescript((HERE / "cancel-archive.sql").read_text())
        self.db.executescript("""
          CREATE TRIGGER test_abort_move BEFORE DELETE ON cancelled_shipment_upload
          BEGIN SELECT RAISE(ABORT, 'simulated archive write failure'); END;
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated archive write failure"):
            archive_cancel(self.database, *key)
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        self.assertEqual(self.db.execute("SELECT count(*) FROM archived_shipment_cancellation").fetchone(), (0,))
        self.db.execute("DROP TRIGGER test_abort_move")

        self.assertEqual(archive_cancel(self.database, *key), "ARCHIVED")
        self.assertEqual(archive_cancel(self.database, *key), "REPLAY")
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertEqual(self.db.execute("SELECT progress_version,removed_parts FROM archived_shipment_cancellation")
                         .fetchone(), (version, 1))

        with self.listen():
            self.assertEqual(self.send(200)["state"], "CANCELLED")
            self.assertTrue(self.request("DELETE", 200, version)["replayed"])
            self.request("DELETE", 409, "0" * 64)
            self.send(409, [self.west])
        with self.serve():
            self.send(409, [self.east, self.west])
        # SQL guard protects an older writer even if it does not call the new reader.
        with self.assertRaisesRegex(sqlite3.IntegrityError, "shipment upload: cancelled"):
            self.db.execute("""INSERT INTO shipment_batch
                (supplier,batch_id,digest,part_count,row_count,pieces) VALUES (?,?,?,?,?,?)""",
                            (*key, "a" * 64, 2, 4, 8))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "shipment upload: cancelled"):
            self.db.execute("""INSERT INTO pending_shipment_part
                (supplier,batch_id,part_id,plan_digest,rows_json) VALUES (?,?,?,?,?)""",
                            (*key, "west", "a" * 64, "[]"))
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        print("archive rollback preserved hot cancellation; replay preserved original archived outcome; late XLSX 409 at both entrances, no receipt or shipment rows")
        print("SQLite", sqlite3.sqlite_version)


if __name__ == "__main__":
    unittest.main()
