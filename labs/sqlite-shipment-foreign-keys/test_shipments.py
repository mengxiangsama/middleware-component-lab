from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from shipments import SCHEMA, connect, import_package_before_header


class ShipmentForeignKeyTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "shipment.sqlite"
        with closing(connect(self.path)) as db:
            db.executescript(SCHEMA)

    def test_deferred_check_requires_parent_at_commit(self):
        with closing(connect(self.path)) as db:
            import_package_before_header(db, 501, 101, True)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                import_package_before_header(db, 502, 102, False)
            self.assertFalse(db.in_transaction)
        with closing(connect(self.path)) as fresh:
            self.assertEqual(fresh.execute("SELECT * FROM shipment").fetchall(), [(101,)])
            self.assertEqual(fresh.execute("SELECT * FROM package").fetchall(), [(501, 101)])
            self.assertEqual(fresh.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_enabling_a_new_connection_does_not_repair_legacy_orphan(self):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as legacy:
            legacy.execute("PRAGMA foreign_keys = OFF")
            legacy.execute("INSERT INTO package VALUES (501, 101)")
        with closing(connect(self.path)) as fresh:
            self.assertEqual(fresh.execute("PRAGMA foreign_key_check").fetchall(),
                             [("package", 501, "shipment", 0)])
            with self.assertRaises(sqlite3.IntegrityError):
                fresh.execute("INSERT INTO package VALUES (502, 102)")
            self.assertEqual(fresh.execute("SELECT * FROM package").fetchall(), [(501, 101)])

    def test_enabling_inside_transaction_is_not_effective(self):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as raw:
            raw.execute("PRAGMA foreign_keys = OFF")
            raw.execute("BEGIN")
            raw.execute("PRAGMA foreign_keys = ON")
            self.assertEqual(raw.execute("PRAGMA foreign_keys").fetchone(), (0,))
            raw.execute("ROLLBACK")
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone(), (1,))
