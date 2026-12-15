"""An optional per-supplier ownership rule, tested with actual XLSX and file SQLite."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from threading import Barrier
import unittest

from register_batch import ShipmentConflict, enable_single_batch, lookup, register
from verify_http import PLAN, UploadFixture, workbook


def files(plan):
    return [(part, workbook(rows)) for part, rows in plan]


class OwnershipTest(UploadFixture):
    def counts(self):
        return self.db.execute("""
            SELECT (SELECT count(*) FROM shipment_batch), count(*), coalesce(sum(quantity),0)
            FROM shipment_entry
        """).fetchone()

    def staged(self, batch, plan):
        uploads = []
        for part, payload in files(plan):
            path = self.staging / f"{batch}-{part}.xlsx"
            path.write_bytes(payload)
            uploads.append((part, path))
        return uploads

    def test_existing_history_prevents_activation(self):
        # No global rule. Two valid independent batches can contain the very same files.
        uploads = self.staged("legacy", PLAN)
        for batch in ("A", "B"):
            self.assertFalse(register(self.database, "legacy", batch, uploads, PLAN)[1])
        self.assertEqual(self.counts(), (2, 8, 16))
        before = list(self.db.iterdump())
        with self.assertRaises(ShipmentConflict):
            enable_single_batch(self.database, "legacy")
        self.assertEqual(list(self.db.iterdump()), before)  # Includes transactional DDL.
        self.assertTrue(enable_single_batch(self.database, "other"))
        with self.assertRaises(ShipmentConflict):
            enable_single_batch(self.database, "legacy")
        self.assertEqual(self.db.execute("SELECT * FROM single_batch_supplier").fetchall(), [("other",)])
        self.assertTrue(register(self.database, "legacy", "B", uploads, PLAN)[1])
        self.assertEqual(self.counts(), (2, 8, 16))
        print("PASS history: same files under A/B=2 receipts/8 rows/16 pieces, opt-in blocked, data intact")

    def test_http_overlap_and_recovery(self):
        # Activate after the first committed batch. Its existing rows must count too.
        with self.serve():
            first = self.send(201, [self.east, self.west])["receipt"]
        self.assertTrue(enable_single_batch(self.database, "vendor-A"))
        self.assertFalse(enable_single_batch(self.database, "vendor-A"))
        error = {"error": "waybill already registered in another batch"}
        with self.serve(batch_id="out-18"):
            self.assertEqual(self.send(409, [self.east, self.west]), error)
            self.send(404)

        # Even if the supplier changes the piece count and warehouse, the last ID is owned.
        east = ("east", [("new-1", 1), ("new-2", 2)])
        overlap = [east, ("west", [("new-3", 3), ("000123", 9)])]
        with self.serve(overlap, batch_id="out-18"):
            self.assertEqual(self.send(409, files(overlap)), error)
            self.send(404)
            self.check_state(first)
        with self.serve():
            self.assertEqual(self.send(200, [self.west, self.east]), {"receipt": first, "replayed": True})
            self.check_state(first)
        print("PASS HTTP: identical retry under new batch=409, last row overlap=409, GET=404, original=200/4/8")

        # New authorized manifest for the uncommitted batch, with the earlier three rows unchanged.
        corrected = [east, ("west", [("new-3", 3), ("new-4", 1)])]
        with self.serve(corrected, batch_id="out-18"):
            saved = self.send(201, files(corrected))["receipt"]
            self.assertEqual(self.send(200)["receipt"], saved)
            self.assertEqual(self.send(200, files(corrected)), {"receipt": saved, "replayed": True})
        self.assertEqual(self.counts(), (2, 8, 15))
        print("PASS correction: out-18 accepted=201, replay=200, total=2 receipts/8 rows/15 pieces")

    def test_scoped_and_verbatim(self):
        for supplier in ("A", "B"):
            self.assertTrue(enable_single_batch(self.database, supplier))
        duplicate = [("east", [("000123", 2)]), ("west", [("000123", 3)])]
        book = self.staged("first", duplicate)
        for supplier in ("A", "B", "free"):
            self.assertFalse(register(self.database, supplier, "one", book, duplicate)[1])
        self.assertFalse(register(self.database, "free", "two", book, duplicate)[1])
        short = [("east", [("123", 1)])]
        self.assertFalse(register(self.database, "A", "two", self.staged("short", short), short)[1])
        self.assertEqual(self.counts(), (5, 9, 21))
        print("PASS scope: same batch across parts kept, 000123 != 123, independent suppliers and opt-out OK")

    def test_race_for_one_waybill(self):
        self.assertTrue(enable_single_batch(self.database, "A"))
        gate = Barrier(2, timeout=5)

        def worker(batch, uploads, plan):
            gate.wait()
            try:
                register(self.database, "A", batch, uploads, plan)
                return "saved"
            except ShipmentConflict:
                return "conflict"

        plans = {batch: [("east", [(batch, 1)]), ("west", [("shared", 2)])]
                 for batch in ("one", "two")}
        inputs = [(batch, self.staged(batch, plan), plan) for batch, plan in plans.items()]
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = {args[0]: pool.submit(worker, *args) for args in inputs}
            winners = [key for key, job in jobs.items() if job.result(timeout=10) == "saved"]
        self.assertEqual(len(winners), 1)
        winner, = winners
        self.assertEqual(self.counts(), (1, 2, 3))
        self.assertEqual(self.db.execute("SELECT batch_id, shipment_id FROM shipment_entry "
                                         "ORDER BY part_id").fetchall(), [(winner, winner), (winner, "shared")])
        for batch, uploads, plan in inputs:
            if batch == winner:
                receipt = lookup(self.database, "A", batch)
                self.assertEqual(register(self.database, "A", batch, uploads, plan), (receipt, True))
            else:
                self.assertIsNone(lookup(self.database, "A", batch))
                with self.assertRaises(ShipmentConflict):
                    register(self.database, "A", batch, uploads, plan)
        self.assertEqual(self.counts(), (1, 2, 3))
        print("PASS competing batches: saved=1 conflict=1, winner replayed, loser absent, rows=2 pieces=3")

    def test_activation_does_not_trust_a_trigger_name(self):
        self.db.execute("""CREATE TRIGGER enforce_shipment_owner
                           AFTER INSERT ON shipment_entry BEGIN SELECT 1; END""")
        before = list(self.db.iterdump())
        with self.assertRaisesRegex(sqlite3.DatabaseError, "review schema"):
            enable_single_batch(self.database, "vendor-A")
        self.assertEqual(list(self.db.iterdump()), before)
        print("PASS migration: unrelated same-name trigger preserved, no opt-in or partial DDL")

    def test_abort_only_reverts_the_failing_statement(self):
        self.assertTrue(enable_single_batch(self.database, "vendor-A"))
        register(self.database, "vendor-A", "original", self.staged("original", PLAN), PLAN)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("INSERT INTO shipment_batch VALUES ('vendor-A','probe','control',2,4,7)")
            insert = "INSERT INTO shipment_entry VALUES ('vendor-A','probe',?,?,?,?)"
            self.db.executemany(insert, [("east", 1, "new-1", 1), ("east", 2, "new-2", 2),
                                          ("west", 1, "new-3", 3)])
            with self.assertRaises(sqlite3.IntegrityError) as caught:
                self.db.execute(insert, ("west", 2, "000123", 1))
            self.assertEqual(caught.exception.sqlite_errorname, "SQLITE_CONSTRAINT_TRIGGER")
            self.assertTrue(self.db.in_transaction)
            self.assertEqual(self.counts(), (2, 7, 14))
            self.assertIsNone(lookup(self.database, "vendor-A", "probe"))
        finally:
            self.db.rollback()
        self.assertEqual(self.counts(), (1, 4, 8))
        print("PASS ABORT: writer still sees receipt + 3 rows, observer sees no probe, rollback leaves 1/4/8")

    def test_busy_activation_and_unrelated_error(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                enable_single_batch(self.database, "vendor-A", timeout=0.05)
        finally:
            self.db.rollback()
        self.assertTrue(enable_single_batch(self.database, "vendor-A"))
        self.db.execute("""CREATE TRIGGER unexpected BEFORE INSERT ON shipment_entry
                         WHEN NEW.part_id='west' AND NEW.ordinal=2
                         BEGIN SELECT RAISE(ABORT, 'different constraint'); END""")
        with self.serve():
            self.send(503, [self.east, self.west])
            self.send(404)
        self.check_state()
        print("PASS failures: busy activation retried, unrelated trigger=503, no receipt or entries")


if __name__ == "__main__":
    unittest.main(verbosity=2)
