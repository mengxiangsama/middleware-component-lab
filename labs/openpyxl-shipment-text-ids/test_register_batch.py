"""Synthetic workbooks, real file SQLite, no upload server or external warehouse."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from openpyxl import Workbook

from register_batch import BatchConflict, lookup, register


class BatchTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="shipment-batch-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "warehouse.db"
        sql = Path(__file__).with_name("batch.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(sql)
        # The independent expected list is not derived from either workbook.
        self.plan = [("east", [("000123", 2), ("000123", 2)]),
                     ("west", [("123", 1), ("2127309374354919425-2", 3)])]
        self.east = self.save("left", [("000123", 2), ("000123", 2)])
        self.west = self.save("right", [("2127309374354919425-2", 3), ("123", 1)])
        self.uploads = [("west", self.west), ("east", self.east)]

    def save(self, directory, rows, *, hidden=False):
        # Different suppliers' export tools may always choose the same filename.
        path = self.root / directory / "dispatch.xlsx"
        path.parent.mkdir()
        with closing(Workbook()) as book:
            sheet = book.active
            sheet.title = "shipments"
            sheet.append(("shipment_id", "quantity"))
            for row in rows:
                sheet.append(row)
            if hidden:
                book.create_sheet("cover")
                sheet.sheet_state = "hidden"
            book.save(path)
        return path

    def submit(self, uploads=None, plan=None, supplier="S1", **options):
        return register(self.db, supplier, "B1",
                        self.uploads if uploads is None else uploads,
                        self.plan if plan is None else plan, **options)

    def rows(self, sql):
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(sql).fetchall()

    def counts(self):
        return self.rows("SELECT (SELECT count(*) FROM shipment_batch), "
                         "count(*), coalesce(sum(quantity), 0) FROM shipment_entry")[0]

    def test_complete_replay_and_read_only_lookup(self):
        self.assertIsNone(lookup(self.db, "S1", "B1"))
        self.assertEqual(self.east.name, self.west.name)
        receipt, replay = self.submit()
        self.assertFalse(replay)
        self.assertEqual((receipt.part_count, receipt.row_count, receipt.pieces), (2, 4, 8))
        self.assertEqual(lookup(self.db, "S1", "B1"), receipt)
        self.assertIsNone(lookup(self.db, "S2", "B1"))
        reordered = self.save("new", [("123", 1), ("2127309374354919425-2", 3)])
        self.assertEqual(self.submit([("east", self.east), ("west", reordered)]), (receipt, True))
        self.assertEqual(self.rows(
            "SELECT part_id, ordinal, shipment_id, quantity FROM shipment_entry ORDER BY part_id, ordinal"),
            [("east", 1, "000123", 2), ("east", 2, "000123", 2),
             ("west", 1, "2127309374354919425-2", 3), ("west", 2, "123", 1)])
        self.assertEqual(self.counts(), (1, 4, 8))
        self.assertFalse(self.submit(supplier="S2")[1])
        self.assertEqual(self.counts(), (2, 8, 16))
        print("PASS replay: two same-name files, 4 rows/8 pieces, 1 receipt, second supplier independent")

    def test_missing_extra_duplicate_and_swapped_parts(self):
        # Both parts contain two records and four pieces. Even the global multiset matches on swap.
        for uploads in ([], self.uploads[:1], self.uploads + [("extra", self.east)],
                        self.uploads + [("east", self.east)],
                        [("east", self.west), ("west", self.east)]):
            with self.assertRaises(ValueError):
                self.submit(uploads)
            self.assertEqual(self.counts(), (0, 0, 0))
        with self.assertRaisesRegex(ValueError, "pairs"):
            self.submit({"xy": self.east})
        with self.assertRaisesRegex(ValueError, "staged"):
            self.submit([("east", None), ("west", self.west)])
        with self.assertRaisesRegex(ValueError, "duplicate part"):
            self.submit(plan=self.plan + [self.plan[0]])
        empty = self.save("empty", [])
        with self.assertRaisesRegex(ValueError, "empty shipment list"):
            self.submit([("east", empty)], [("east", [])])
        self.assertEqual(self.counts(), (0, 0, 0))
        print("PASS parts: missing/extra/duplicate/empty/swapped rejected, receipts=0 rows=0")

    def test_invalid_last_file_then_correct(self):
        bad = self.save("bad", [("123", 1), (2127309374354919425, 3)])
        hidden = self.save("hidden", [("123", 1), ("2127309374354919425-2", 3)], hidden=True)
        for file, problem in [(bad, "part west: shipments!A3"), (hidden, "expected a visible worksheet")]:
            with self.assertRaisesRegex(ValueError, problem):
                self.submit([("east", self.east), ("west", file)])
            self.assertEqual(self.counts(), (0, 0, 0))
        self.assertFalse(self.submit()[1])
        self.assertEqual(self.counts(), (1, 4, 8))
        print("PASS correction: west numeric A3 or hidden target rejected, same batch corrected=4/8")

    def test_changed_manifest_cannot_replace_committed_batch(self):
        receipt, _ = self.submit()
        # Even if upstream supplies a different matching plan later, the ID is already bound.
        moved = [("west", self.east), ("east", self.west)]
        changed = [("west", self.plan[0][1]), ("east", self.plan[1][1])]
        with self.assertRaises(BatchConflict):
            self.submit(moved, changed)
        self.assertEqual(lookup(self.db, "S1", "B1"), receipt)
        self.assertEqual(self.counts(), (1, 4, 8))
        print("PASS conflict: same batch and totals but changed allocation, original receipt preserved")

    def test_database_rejects_last_row(self):
        with closing(sqlite3.connect(self.db)) as admin:
            admin.execute("""CREATE TRIGGER reject_last BEFORE INSERT ON shipment_entry
                WHEN NEW.part_id='west' AND NEW.ordinal=2
                  AND (SELECT count(*) FROM shipment_entry)=3
                  AND (SELECT count(*) FROM shipment_batch)=1
                BEGIN SELECT RAISE(ABORT, 'last row refused'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "last row refused"):
                self.submit()
            self.assertEqual(self.counts(), (0, 0, 0))
            self.assertIsNone(lookup(self.db, "S1", "B1"))
            admin.execute("DROP TRIGGER reject_last")
        self.assertFalse(self.submit()[1])
        self.assertEqual(self.counts(), (1, 4, 8))
        print("PASS rollback: receipt and 3 earlier rows rolled back, retry=1 receipt/4 rows/8 pieces")

    def test_writer_busy_then_concurrent_replay(self):
        with closing(sqlite3.connect(self.db, isolation_level=None)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("INSERT INTO shipment_batch VALUES ('S1','B1','uncommitted',2,4,8)")
            self.assertIsNone(lookup(self.db, "S1", "B1"))
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                self.submit(timeout=0.05)
            self.assertEqual(self.counts(), (0, 0, 0))
            writer.rollback()
        gate = Barrier(2)

        def worker():
            gate.wait(timeout=5)
            return self.submit()

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(worker) for _ in range(2)]
            results = [job.result(timeout=8) for job in jobs]
        self.assertEqual(sorted(replayed for _, replayed in results), [False, True])
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(self.counts(), (1, 4, 8))
        print("PASS writers: pending receipt invisible, busy left 0/0, concurrent retry inserted=1 replayed=1, final=4/8")

    def test_concurrent_changed_plan_has_one_winner(self):
        # Two individually valid plans race for the same supplier and batch.
        choices = [
            (self.uploads, self.plan),
            ([("west", self.east), ("east", self.west)],
             [("west", self.plan[0][1]), ("east", self.plan[1][1])]),
        ]
        gate = Barrier(2)

        def worker(choice):
            gate.wait(timeout=5)
            try:
                return self.submit(*choice)
            except BatchConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, choices))
        self.assertEqual(results.count(None), 1)
        winner = 1 - results.index(None)
        receipt, replay = results[winner]
        self.assertFalse(replay)
        self.assertEqual(lookup(self.db, "S1", "B1"), receipt)
        self.assertEqual(self.submit(*choices[winner]), (receipt, True))
        self.assertEqual(self.counts(), (1, 4, 8))
        registered = self.rows("SELECT part_id, shipment_id, quantity FROM shipment_entry")
        self.assertCountEqual(registered, [(part, key, n) for part, rows in choices[winner][1]
                                           for key, n in rows])
        print("PASS competing plans: inserted=1 conflict=1, receipt and rows agree with winner")

    def test_missing_database_not_silently_created(self):
        self.db.unlink()
        with self.assertRaises(sqlite3.OperationalError):
            lookup(self.db, "S1", "B1")
        with self.assertRaises(sqlite3.OperationalError):
            self.submit()
        self.assertFalse(self.db.exists())
