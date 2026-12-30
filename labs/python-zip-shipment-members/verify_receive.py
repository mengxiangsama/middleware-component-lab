"""Real ZIP files, independent SQLite connections and a durable replay check."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from receive import Conflict, SCHEMA, receive
from verify import pack


class Intake(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        with self.connect() as db:
            db.executescript(SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.root / "local.db", isolation_level=None, timeout=3)
        db.execute("PRAGMA foreign_keys=ON")
        return closing(db)

    def archive(self, batch, rows):
        path = self.root / (batch + ".zip")
        csv = "tracking,units\n" + "".join(row + "\n" for row in rows)
        pack(path, [("shipment.csv", csv), ("batch.json", json.dumps({"batch": batch, "rows": len(rows)}))])
        return path

    def test_concurrent(self):
        path = self.archive("A", ["000021,2", "000038,5"])
        gate = Barrier(2, timeout=5)

        def worker(_):
            with self.connect() as db:
                gate.wait()
                return receive(db, path, "A")

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(worker, range(2))), ["accepted", "replay"])
        with self.connect() as db:
            self.archive("A", ["000038,5", "000021,2"])
            self.assertEqual(receive(db, path, "A"), "replay")
            self.archive("A", ["000021,5", "000038,2"])
            with self.assertRaisesRegex(Conflict, "changed batch"):
                receive(db, path, "A")
            other = self.archive("B", ["000099,1", "000021,2"])
            with self.assertRaisesRegex(Conflict, "tracking already"):
                receive(db, other, "B")
            self.assertEqual(db.execute("SELECT * FROM receipt").fetchall(), [("A",)])
            self.assertEqual(db.execute("SELECT * FROM shipment ORDER BY tracking").fetchall(),
                             [("000021", 2, "A"), ("000038", 5, "A")])
            self.archive("B", ["000099,1"])
            self.assertEqual(receive(db, other, "B"), "accepted")
            self.assertEqual(db.execute("SELECT count(*), sum(units) FROM shipment").fetchone(), (3, 8))
        print("race=accepted+replay reordered=replay swapped=conflict retained=2/7")
        print("overlap=rollback corrected=3/8")

    def test_bad_input(self):
        with self.connect() as db:
            for value in ("1_0", "0", " 2", str(2**63), ""):
                with self.assertRaises(ValueError):
                    receive(db, self.archive("X", ["0001," + value]), "X")
            with self.assertRaises(ValueError):
                receive(db, self.archive("X", ["0001,1"]), "Y")
            self.assertEqual(db.execute("SELECT * FROM receipt").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
