"""Run with a disposable database, real workbooks, loopback HTTP and SQLite's own clock."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
import time
import unittest

from expire_uploads import expire_one, sweep_once
from register_batch import ProgressConflict, write_transaction
from verify_cancel import CancelFixture
from verify_http import PLAN, workbook


class ExpiryTest(CancelFixture):
    def setUp(self):
        super().setUp()
        self.migrate()

    def enable(self, ms):
        self.db.executescript(Path(__file__).with_name("expiry.sql").read_text())
        self.db.execute("INSERT INTO shipment_expiry_policy VALUES ('vendor-A',?)", (ms,))

    def clock(self):
        return self.db.execute("SELECT * FROM shipment_expiry_deadline").fetchone()

    def now(self):
        return self.db.execute("SELECT now_ms FROM shipment_expiry_time").fetchone()[0]

    def wait_due(self, end):
        stop = time.monotonic() + 2
        while self.now() < end:
            self.assertLess(time.monotonic(), stop)
            time.sleep(.005)

    def test_deadline_is_frozen_and_sweep_is_replay_safe(self):
        self.enable(60000)
        plan = PLAN + [("north", [("n1", 2)])]
        with self.listen(plan=plan):
            self.send(400, [("east", workbook([("wrong", 1)]))])
            self.assertIsNone(self.clock())
            first = self.now()
            self.assertLess(abs(first - time.time_ns() // 1_000_000), 1000)
            self.send(202, [self.east])
            end = self.send(200)["expires_ms"]
            self.assertLessEqual(first + 60000, end)
            self.assertLessEqual(end, self.now() + 60000)
            self.db.execute("UPDATE shipment_expiry_policy SET window_ms=300000")
            self.assertTrue(self.send(202, [self.east])["replayed"])
            self.send(202, [("north", workbook(plan[-1][1]))])
        with self.listen(plan=plan):
            progress = self.send(200)
            self.assertEqual((progress["expires_ms"], progress["expired"]), (end, False))
            self.assertEqual(list(sweep_once(self.database, lambda *k: None).results), [])
            key = self.clock()[:3]
            self.assertEqual(expire_one(self.database, key, plan), "NOT_DUE")
            # Inject a past deadline for this multi-part case. Other tests wait for real time.
            self.db.execute("UPDATE shipment_expiry_deadline SET expires_ms=0")
            overdue = self.send(200)
            self.assertEqual((overdue["state"], overdue["expired"]), ("RECEIVING", True))
            self.assertEqual(self.counts(), (2, 0, 0, 0))
            self.assertEqual(sweep_once(self.database, lambda *k: plan).results, {key: "EXPIRED"})
            self.assertEqual(sweep_once(self.database, lambda *k: plan).results, {})
            self.assertEqual(expire_one(self.database, key, plan), "CANCELLED")
            self.assertEqual(self.send(200)["removed_parts"], 2)
            self.send(409, [self.west])
            self.assertEqual(self.counts(), (0, 1, 0, 0))
            self.assertIsNone(self.clock())
        print("PASS frozen: invalid=400, replay + north + policy change + reopen kept deadline,"
              " injected overdue, removed=2, rescan empty, stale=CANCELLED")

    def test_waiting_last_part_cannot_beat_a_delayed_sweep(self):
        self.enable(1000)
        arrived = Event()
        with self.listen(allowed=False, arrivals={"POST": arrived}), ThreadPoolExecutor(1) as pool:
            self.send(202, [self.east])
            end = self.send(200)["expires_ms"]
            arrived.clear()
            self.db.execute("BEGIN IMMEDIATE")
            try:
                last = pool.submit(self.send, 409, [self.west])
                self.assertTrue(arrived.wait(1))
                while not list(self.staging.glob("*/0.xlsx")):
                    self.assertLess(self.now(), end)
                    time.sleep(.005)
                self.assertLess(self.now(), end)
                self.assertFalse(last.done())
                self.wait_due(end)
            finally:
                self.db.rollback()
            self.assertEqual(last.result(timeout=5)["error"], "upload expired")
            self.assertEqual(self.send(200)["state"], "CANCELLED")
            self.assertIsNone(self.clock())
        with self.serve():
            self.send(409, [self.east, self.west])
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        print("PASS lock: last XLSX staged before deadline, writer released after deadline,"
              " no sweep, POST=409, full=409, pending/cancel/receipt/rows=0/1/0/0")

    def test_sweep_requires_original_plan_and_atomic_cleanup(self):
        self.enable(250)
        with self.listen():
            self.start()
            key = self.clock()[:3]
            self.wait_due(self.clock()[3])
            self.assertEqual(sweep_once(self.database, lambda *k: None).results, {key: "CHECK_PLAN"})
            changed = PLAN[:1] + [("west", [("other", 4)])]
            self.assertEqual(sweep_once(self.database, lambda *k: changed).results[key], "CHECK_PLAN_OR_STORAGE")
            self.db.executescript("""
                CREATE TRIGGER fail_cleanup AFTER DELETE ON pending_shipment_part
                BEGIN SELECT RAISE(ABORT, 'cleanup rejected'); END;
            """)
            self.assertEqual(sweep_once(self.database, lambda *k: PLAN).results[key], "CHECK_PLAN_OR_STORAGE")
            self.send(503, [self.west])
            self.assertEqual(self.counts(), (1, 0, 0, 0))
            self.assertEqual(list(sweep_once(self.database, lambda *k: None).results), [key])
            self.db.execute("DROP TRIGGER fail_cleanup")
            self.assertEqual(sweep_once(self.database, lambda *k: PLAN).results[key], "EXPIRED")
            self.assertEqual(self.counts(), (0, 1, 0, 0))
            self.assertIsNone(self.clock())
        print("PASS sweep: real timeout, missing/changed plan retained, delete failure=503,"
              " rollback=1/0/0/0 with deadline, retry=EXPIRED 0/1/0/0")

    def test_failed_head_does_not_starve_the_next_supplier(self):
        self.enable(60000)
        for supplier in ("vendor-B", "vendor-C"):
            self.db.execute("INSERT INTO shipment_expiry_policy VALUES (?,60000)", (supplier,))
        for supplier in ("vendor-A", "vendor-B", "vendor-C"):
            with self.listen(supplier=supplier):
                self.start()
        self.db.execute("UPDATE shipment_expiry_deadline SET expires_ms=0")

        def resolve(supplier, batch_id, digest):
            return {"vendor-A": [("east", None)], "vendor-C": PLAN}[supplier]

        first = sweep_once(self.database, resolve, limit=2)
        self.assertEqual(list(first.results.values()), ["CHECK_PLAN_OR_STORAGE"] * 2)
        self.assertEqual(first.next_cursor, (0, "vendor-B", "out-17"))
        second = sweep_once(self.database, resolve, limit=2, after=first.next_cursor)
        self.assertEqual(list(second.results.values()), ["EXPIRED"])
        self.assertIsNone(second.next_cursor)
        self.assertEqual(self.counts("vendor-C"), (0, 1, 0, 0))
        for supplier in ("vendor-A", "vendor-B"):
            self.assertEqual(self.counts(supplier), (1, 0, 0, 0))
        retry = sweep_once(self.database, lambda *k: PLAN)
        self.assertEqual(list(retry.results.values()), ["EXPIRED", "EXPIRED"])
        self.assertIsNone(self.clock())
        print("PASS cursor: tied deadlines, malformed A and missing B retained, C expired,"
              " restored plans swept A+B")

    def test_legacy_writer_guards(self):
        self.enable(60000)
        with self.listen():
            self.start()
            key = self.clock()[:3]
            self.db.execute("UPDATE shipment_expiry_deadline SET expires_ms=0")
            with self.assertRaisesRegex(ProgressConflict, "deadline crossed"):
                with write_transaction(self.database) as db:
                    db.execute("INSERT INTO pending_shipment_part VALUES (?,?,'west',?,'[]')", key)
            with self.assertRaisesRegex(ProgressConflict, "deadline crossed"):
                with write_transaction(self.database) as db:
                    db.execute("DELETE FROM pending_shipment_part")
                    db.execute("INSERT INTO shipment_batch VALUES (?,?,?,2,4,8)", key)
            self.assertEqual(self.counts(), (1, 0, 0, 0))
            self.db.execute("DROP TRIGGER shipment_expiry_receipt")
            self.send(503, [self.west])
            self.assertEqual(self.counts(), (1, 0, 0, 0))
        print("PASS guards: overdue part and receipt both blocked, prior progress intact,"
              " missing trigger=503")

    def test_terminal_states_disarm_expiry(self):
        self.enable(60000)
        with self.listen():
            self.start()
            key = self.clock()[:3]
            self.check_state(self.send(201, [self.west])["receipt"])
            self.assertIsNone(self.clock())
            self.assertEqual(expire_one(self.database, key, PLAN), "COMMITTED")
            self.assertEqual(self.counts(), (0, 0, 1, 4))
        self.db.execute("INSERT INTO shipment_expiry_policy VALUES ('vendor-B',60000)")
        with self.listen(supplier="vendor-B"):
            version = self.start()
            self.assertEqual(self.clock()[0], "vendor-B")
            self.request("DELETE", 200, version)
            self.assertIsNone(self.clock())
            self.assertEqual(self.counts("vendor-B"), (0, 1, 0, 0))
        print("PASS terminal: A completed=201 1 receipt/4 rows/8 pieces, B manual cancel=200,"
              " same ID, deadlines=0")

    def test_legacy_progress_and_opt_out(self):
        plan = PLAN + [("north", [("n1", 2)])]
        with self.listen(plan=plan):
            self.start()
            self.enable(60000)
            self.send(202, [("north", workbook(plan[-1][1]))])
            self.assertNotIn("expires_ms", self.send(200))
            self.assertEqual(self.counts(), (2, 0, 0, 0))
        with self.listen(supplier="vendor-B"):
            self.start()
            self.assertNotIn("expires_ms", self.send(200))
        self.assertIsNone(self.clock())
        print("PASS opt-in: pre-migration progress and unconfigured supplier remain untimed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
