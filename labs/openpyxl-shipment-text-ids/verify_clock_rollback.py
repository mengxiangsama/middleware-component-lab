"""Real loopback XLSX and SQLite. Inject time only in a disposable database view."""
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import get_context
import os
from pathlib import Path
import sqlite3
from threading import Event
import time
import unittest

from expire_uploads import sweep_once
from register_batch import ProgressConflict, write_transaction
from verify_cancel import CancelFixture
from verify_http import PLAN


class RollbackTest(CancelFixture):
    def setUp(self):
        super().setUp()
        self.migrate()
        self.db.executescript(Path(__file__).with_name("expiry.sql").read_text())
        self.db.execute("INSERT INTO shipment_expiry_policy VALUES ('vendor-A',250)")

    def now(self):
        return self.db.execute("SELECT now_ms FROM shipment_expiry_time").fetchone()[0]

    def wait_for_due(self):
        end = self.db.execute("SELECT expires_ms FROM shipment_expiry_deadline").fetchone()[0]
        until = time.monotonic() + 3
        while self.now() < end:
            self.assertLess(time.monotonic(), until)
            time.sleep(.005)
        return end

    def rewind(self, end):
        # Change only this test database, keeping its real deadline and HTTP payloads.
        self.db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE fixture_clock(now_ms INTEGER NOT NULL);
            DROP VIEW shipment_expiry_time;
            CREATE VIEW shipment_expiry_time AS SELECT now_ms FROM fixture_clock;
        """)
        self.db.execute("INSERT INTO fixture_clock VALUES (?)", (end - 100,))
        self.db.commit()
        self.assertLess(self.now(), end)

    def check_unprotected(self):
        with self.listen():
            self.start()
            end = self.wait_for_due()
            page = sweep_once(self.database, lambda *key: None)
            self.assertEqual(list(page.results.values()), ["CHECK_PLAN"])
            self.assertTrue(self.send(200)["expired"])
        self.rewind(end)
        with self.listen():
            self.assertFalse(self.send(200)["expired"])
            self.check_state(self.send(201, [self.west])["receipt"])
        self.assertEqual(self.counts(), (0, 0, 1, 4))

    def test_unprotected_scan_can_reopen(self):
        self.check_unprotected()
        print("CONTROL read-only sweep: CHECK_PLAN, clock < deadline, late POST=201, counts=0/0/1/4")

    def test_migration_alone_does_not_mark(self):
        self.protect()
        self.check_unprotected()
        print("CONTROL migration only: no remember_due, late POST=201")

    def protect(self):
        self.db.executescript(Path(__file__).with_name("expiry-seen.sql").read_text())

    def marks(self):
        return self.db.execute("""
            SELECT supplier,expires_ms,due_seen FROM shipment_expiry_deadline ORDER BY supplier
        """).fetchall()

    def test_missing_plan_rollback_and_existing_writers(self):
        # Upgrade a live incomplete batch without silently classifying it as due.
        with self.listen():
            self.start()
        self.protect()
        end = self.wait_for_due()
        self.assertEqual(self.marks(), [("vendor-A", end, 0)])
        page = sweep_once(self.database, lambda *key: None, remember_due=True)
        key, = page.results
        self.assertEqual(page.results[key], "CHECK_PLAN")
        self.rewind(end)
        with self.listen():
            status = self.send(200)
            self.assertEqual((status["expired"], status["expires_ms"]), (True, end))
            self.assertEqual(self.marks(), [("vendor-A", end, 1)])
            with self.assertRaisesRegex(ProgressConflict, "deadline crossed"):
                with write_transaction(self.database) as db:
                    db.execute("INSERT INTO pending_shipment_part VALUES (?,?,'west',?,'[]')", key)
            with self.assertRaisesRegex(ProgressConflict, "deadline crossed"):
                with write_transaction(self.database) as db:
                    db.execute("DELETE FROM pending_shipment_part")
                    db.execute("INSERT INTO shipment_batch VALUES (?,?,?,2,4,8)", key)
            self.assertEqual(self.counts(), (1, 0, 0, 0))
            self.assertEqual(self.send(409, [self.west])["error"], "upload expired")
            self.assertEqual(self.send(200)["state"], "CANCELLED")
        with self.serve():
            self.send(409, [self.east, self.west])
        self.assertEqual(self.marks(), [])
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        print("PASS CHECK_PLAN + rewind: expired=true, both legacy writes refused, late/full=409/409, counts=0/1/0/0")

    def test_rollback_of_cleanup_does_not_rollback_observation(self):
        self.protect()
        with self.listen():
            self.start()
            end = self.wait_for_due()
            self.db.executescript("""
                CREATE TRIGGER break_cleanup AFTER DELETE ON pending_shipment_part
                BEGIN SELECT RAISE(ABORT,'cleanup failed'); END;
            """)
            failed = sweep_once(self.database, lambda *key: PLAN, remember_due=True)
            key, = failed.results
            self.assertEqual(failed.results[key], "CHECK_PLAN_OR_STORAGE")
            self.rewind(end)
            self.send(503, [self.west])
            self.assertEqual(self.marks(), [("vendor-A", end, 1)])
            self.assertEqual(self.counts(), (1, 0, 0, 0))
            self.db.execute("DROP TRIGGER break_cleanup")
        changed = PLAN[:1] + [("west", [("wrong", 4)])]
        wrong = sweep_once(self.database, lambda *key: changed, remember_due=True)
        self.assertEqual(wrong.results[key], "CHECK_PLAN_OR_STORAGE")
        self.assertEqual(self.counts(), (1, 0, 0, 0))
        recovered = sweep_once(self.database, lambda *key: PLAN, remember_due=True)
        self.assertEqual(recovered.results, {key: "EXPIRED"})
        self.assertEqual(sweep_once(self.database, lambda *key: PLAN, remember_due=True).results, {})
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        self.assertEqual(self.marks(), [])
        print("PASS cleanup aborted + rewind: POST=503, counts=1/0/0/0, changed plan held, original=EXPIRED once")

    def test_slow_resolver_releases_lock_and_rechecks_terminal_state(self):
        self.protect()
        entered, resume = Event(), Event()

        def resolve(*key):
            entered.set()
            self.assertTrue(resume.wait(8))
            return PLAN

        with self.listen(), ThreadPoolExecutor(1) as pool:
            self.start()
            end = self.wait_for_due()
            future = pool.submit(sweep_once, self.database, resolve, remember_due=True)
            try:
                self.assertTrue(entered.wait(4))
                self.assertEqual(self.marks(), [("vendor-A", end, 1)])
                self.rewind(end)
                self.send(409, [self.west])
                self.assertEqual(self.counts(), (0, 1, 0, 0))
            finally:
                resume.set()
            self.assertEqual(list(future.result(timeout=4).results.values()), ["CANCELLED"])
        self.assertEqual(self.marks(), [])
        print("PASS resolver paused outside lock: POST=409, resolver resumed=CANCELLED, one cancellation")

    def test_page_failure_ties_and_unseen_rows(self):
        self.protect()
        self.db.execute("UPDATE shipment_expiry_policy SET window_ms=60000")
        for vendor in ("vendor-B", "vendor-C"):
            self.db.execute("INSERT INTO shipment_expiry_policy VALUES (?,60000)", (vendor,))
        for vendor in ("vendor-A", "vendor-B", "vendor-C"):
            with self.listen(supplier=vendor):
                self.start()
        end = self.now()
        self.db.execute("UPDATE shipment_expiry_deadline SET expires_ms=?", (end,))
        self.db.executescript("""
            CREATE TRIGGER interrupt_page AFTER UPDATE OF due_seen ON shipment_expiry_deadline
            WHEN NEW.supplier='vendor-B' BEGIN SELECT RAISE(ABORT,'page failed'); END;
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "page failed"):
            sweep_once(self.database, lambda *key: self.fail("lookup before commit"),
                       limit=2, remember_due=True)
        self.assertEqual([row[2] for row in self.marks()], [0, 0, 0])
        self.db.execute("DROP TRIGGER interrupt_page")
        first = sweep_once(self.database, lambda *key: None, limit=2, remember_due=True)
        self.assertEqual(first.next_cursor, (end, "vendor-B", "out-17"))
        self.assertEqual([row[2] for row in self.marks()], [1, 1, 0])
        self.rewind(end)
        later = sweep_once(self.database, lambda *key: PLAN, limit=2, after=first.next_cursor,
                           remember_due=True)
        self.assertEqual(later.results, {})
        with self.listen(supplier="vendor-C"):
            self.assertFalse(self.send(200)["expired"])
            self.send(201, [self.west])
        self.assertEqual(self.counts("vendor-C"), (0, 0, 1, 4))
        retry = sweep_once(self.database, lambda *key: PLAN, remember_due=True)
        self.assertEqual([(k[0], v) for k, v in retry.results.items()],
                         [("vendor-A", "EXPIRED"), ("vendor-B", "EXPIRED")])
        self.assertEqual(self.marks(), [])
        print("PASS tied page: failure=000, retry=110, rewind left unseen C open, rescanned A+B only")

    def test_clock_changes_during_page(self):
        self.protect()
        self.db.execute("UPDATE shipment_expiry_policy SET window_ms=60000")
        self.db.execute("INSERT INTO shipment_expiry_policy VALUES ('vendor-B',60000)")
        for vendor in ("vendor-A", "vendor-B"):
            with self.listen(supplier=vendor):
                self.start()
        end = self.now()
        self.db.execute("UPDATE shipment_expiry_deadline SET expires_ms=?", (end,))
        self.rewind(end)
        self.db.execute("UPDATE fixture_clock SET now_ms=?", (end,))
        # Both candidates are due at selection. Move time back during the first update.
        self.db.executescript("""
            CREATE TRIGGER move_clock AFTER UPDATE OF due_seen ON shipment_expiry_deadline
            WHEN NEW.supplier='vendor-A' BEGIN UPDATE fixture_clock SET now_ms=now_ms-100; END;
        """)
        page = sweep_once(self.database, lambda *key: None, remember_due=True)
        self.assertEqual(self.now(), end - 100)
        self.assertEqual(list(page.results.values()), ["CHECK_PLAN", "CHECK_PLAN"])
        self.assertEqual(self.marks(), [("vendor-A", end, 1), ("vendor-B", end, 1)])
        self.assertEqual(self.db.execute("SELECT count(*) FROM shipment_expiry_due").fetchone(), (2,))
        print("PASS clock moved inside page: selected at exact deadline, both still due after rewind")

    def test_migration_required_even_for_empty_page(self):
        with self.assertRaisesRegex(sqlite3.OperationalError, "due_seen"):
            sweep_once(self.database, lambda *key: PLAN, remember_due=True)
        self.protect()
        self.assertEqual(sweep_once(self.database, lambda *key: PLAN, remember_due=True).results, {})
        self.db.execute("UPDATE shipment_expiry_policy SET window_ms=60000")
        with self.listen():
            self.start()
            self.assertEqual(sweep_once(self.database, lambda *key: PLAN, remember_due=True).results, {})
            self.assertEqual(self.marks()[0][2], 0)
            self.check_state(self.send(201, [self.west])["receipt"])
        self.assertEqual(self.marks(), [])
        print("PASS missing migration rejected; future deadline unmarked, timely POST=201")

    def test_worker_exit_before_manifest_lookup(self):
        self.protect()
        with self.listen():
            self.start()
        end = self.wait_for_due()
        worker = get_context("spawn").Process(target=stop_on_lookup, args=(self.database,))
        worker.start()
        try:
            worker.join(10)
            self.assertEqual(worker.exitcode, 72)
        finally:
            if worker.is_alive():
                worker.kill()
                worker.join(5)
            worker.close()
        self.rewind(end)
        self.assertEqual(self.marks(), [("vendor-A", end, 1)])
        self.assertEqual(self.counts(), (1, 0, 0, 0))
        rescan = sweep_once(self.database, lambda *key: PLAN, remember_due=True)
        self.assertEqual(list(rescan.results.values()), ["EXPIRED"])
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        print("PASS worker exit=72 on lookup, rewind, fresh sweep=EXPIRED, counts=0/1/0/0")


def stop_on_lookup(database):
    sweep_once(database, lambda *key: os._exit(72), remember_due=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
