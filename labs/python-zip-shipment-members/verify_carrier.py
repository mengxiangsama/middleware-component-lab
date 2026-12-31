"""Two carriers reuse both identifiers in one local SQLite file."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from receive import CARRIER_SCHEMA, Conflict, receive, receive_carrier
from verify import pack


class CarrierIntake(unittest.TestCase):
    def test_scoped_receipts(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)

        def connect():
            db = sqlite3.connect(root / "carrier.db", isolation_level=None, timeout=3)
            db.execute("PRAGMA foreign_keys=ON")
            return closing(db)

        def archive(carrier, batch, rows):
            path = root / (carrier + batch + ".zip")
            meta = {"carrier": carrier, "batch": batch, "rows": len(rows)}
            csv = "tracking,units\n" + "".join(row + "\n" for row in rows)
            pack(path, [("batch.json", json.dumps(meta)), ("shipment.csv", csv)])
            return path

        east = archive("EAST", "A", ["000021,2"])
        west = archive("WEST", "A", ["000021,5"])
        with connect() as db:
            db.executescript(CARRIER_SCHEMA)
            with self.assertRaises(ValueError):
                receive_carrier(db, east, "A", "WEST")
            with self.assertRaises(ValueError):
                receive_carrier(db, east, "A", None)
            with self.assertRaises(ValueError):
                receive(db, east, "A")
            self.assertEqual(db.execute("SELECT * FROM receipt").fetchall(), [])

        gate = Barrier(4, timeout=5)

        def worker(item):
            carrier, path = item
            with connect() as db:
                gate.wait()
                return carrier, receive_carrier(db, path, "A", carrier)

        with ThreadPoolExecutor(4) as pool:
            results = sorted(pool.map(worker, [("EAST", east), ("WEST", west)] * 2))
        self.assertEqual(results, [(c, r) for c in ("EAST", "WEST") for r in ("accepted", "replay")])
        with connect() as db:
            changed = archive("EAST", "A", ["000021,5"])
            with self.assertRaises(Conflict):
                receive_carrier(db, changed, "A", "EAST")
            duplicate = archive("EAST", "B", ["000099,1", "000021,2"])
            with self.assertRaises(Conflict):
                receive_carrier(db, duplicate, "B", "EAST")
            self.assertEqual(db.execute("SELECT * FROM shipment ORDER BY carrier").fetchall(),
                             [("EAST", "000021", 2, "A"), ("WEST", "000021", 5, "A")])
            good = archive("WEST", "B", ["000099,1"])
            self.assertEqual(receive_carrier(db, good, "B", "WEST"), "accepted")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO shipment VALUES ('EAST','000088',1,'B')")
            self.assertEqual(db.execute("SELECT * FROM receipt ORDER BY carrier,batch").fetchall(),
                             [("EAST", "A"), ("WEST", "A"), ("WEST", "B")])
        print("A/000021: EAST=2 WEST=5 accepted=2 replay=2 wrong carrier rejected")
        print("EAST/B rolled back, WEST/B accepted, foreign receipt rejected")


if __name__ == "__main__":
    unittest.main()
