from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest

ROOT = Path(__file__).resolve().parent
SCHEMA = (ROOT / "schema.sql").read_text()
CREATE_ACTIVE = (ROOT / "create_active.sql").read_text()


class ShipmentUniquenessTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="shipment-active-unique-")
        self.addCleanup(work.cleanup)
        self.db = Path(work.name) / "shipments.sqlite"
        with self.connect() as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            conn.executescript(SCHEMA)

    def connect(self):
        return closing(sqlite3.connect(self.db, timeout=4, isolation_level=None))

    def test_cancel_recreate_and_keep_history(self):
        with self.connect() as conn:
            self.assertEqual(conn.execute(CREATE_ACTIVE, (101, 1, 500)).fetchall(), [(101,)])
            self.assertEqual(conn.execute(CREATE_ACTIVE, (102, 1, 500)).fetchall(), [])
            cancel = """UPDATE shipments SET cancelled_at=?
                        WHERE shipment_id=? AND merchant_id=? AND cancelled_at IS NULL"""
            self.assertEqual(conn.execute(cancel, ("2026-12-04T04:00:00Z", 101, 1)).rowcount, 1)
            self.assertEqual(conn.execute(CREATE_ACTIVE, (102, 1, 500)).fetchall(), [(102,)])
            self.assertEqual(conn.execute(cancel, ("2026-12-04T04:05:00Z", 101, 1)).rowcount, 0)
            self.assertEqual(conn.execute(CREATE_ACTIVE, (103, 2, 500)).fetchall(), [(103,)])
            self.assertEqual(conn.execute("""
                SELECT shipment_id, merchant_id, cancelled_at IS NULL
                  FROM shipments ORDER BY shipment_id
            """).fetchall(), [(101, 1, 0), (102, 1, 1), (103, 2, 1)])

    def test_two_connections_compete_for_same_active_order(self):
        gate = Barrier(2)

        def create(shipment):
            with self.connect() as conn:
                gate.wait(timeout=3)
                return conn.execute(CREATE_ACTIVE, (shipment, 1, 500)).fetchall()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create, [101, 102]))
        self.assertEqual(sorted(map(len, results)), [0, 1])
        winner = next(rows[0] for rows in results if rows)
        with self.connect() as conn:
            self.assertEqual(conn.execute("""
                SELECT shipment_id FROM shipments
                  WHERE merchant_id=1 AND order_id=500 AND cancelled_at IS NULL
            """).fetchall(), [winner])

    def test_conflict_target_must_match_partial_index(self):
        with self.connect() as conn:
            incomplete = CREATE_ACTIVE.replace(" WHERE cancelled_at IS NULL", "")
            with self.assertRaisesRegex(sqlite3.OperationalError, "does not match"):
                conn.execute(incomplete, (101, 1, 500))
            self.assertEqual(conn.execute("SELECT count(*) FROM shipments").fetchone(), (0,))


if __name__ == "__main__":
    print(f"SQLite {sqlite3.sqlite_version}", flush=True)
    unittest.main(verbosity=2)
