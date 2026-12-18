"""Real multipart requests to private loopback servers and a file-backed SQLite database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
from multiprocessing import get_context
from pathlib import Path
from threading import Barrier, Thread
import time
import unittest

from werkzeug.serving import make_server

from register_batch import enable_single_batch
from resume_http import resume_app
from verify_http import EAST, PLAN, WEST, QuietHandler, UploadFixture, multipart, workbook


def child_server(database, staging, pipe):
    app = resume_app(database, staging, "vendor-A", "out-17", PLAN)
    with make_server("127.0.0.1", 0, app, request_handler=QuietHandler) as server:
        with pipe:
            pipe.send(server.server_port)
        server.serve_forever()


class ResumeTest(UploadFixture):
    def setUp(self):
        super().setUp()
        self.db.executescript(Path(__file__).with_name("resume.sql").read_text())
        self.route = "/uploads/out-17"
        self.assertEqual(self.db.execute("PRAGMA journal_mode").fetchone(), ("delete",))

    def pending(self):
        return self.db.execute("SELECT supplier,batch_id,part_id,plan_digest,rows_json "
                               "FROM pending_shipment_part ORDER BY 1,2,3").fetchall()

    @contextmanager
    def listen(self, plan=PLAN, *, supplier="vendor-A", batch="out-17", concurrent=False):
        self.route = f"/uploads/{batch}"
        app = resume_app(self.database, self.staging, supplier, batch, plan)
        rendezvous = Barrier(2, timeout=5)

        def handler(environ, start_response):
            if concurrent and environ["REQUEST_METHOD"] == "POST":
                rendezvous.wait()
            return app(environ, start_response)

        with make_server("127.0.0.1", 0, handler, threaded=concurrent,
                         request_handler=QuietHandler) as server:
            self.port = server.server_port
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                yield
            finally:
                server.shutdown()
                thread.join()

    def test_extra_columns_leave_first_warehouse_pending(self):
        bad = ("west", workbook([*WEST, (None, None, "000999", 7)]))
        with self.listen():
            self.send(202, [self.east])
            before = self.pending()
            self.assertEqual(len(before), 1)
            self.send(400, [bad])
            self.assertEqual(self.pending(), before)
            self.assertEqual(self.send(200)["missing"], ["west"])
            self.check_state()
            saved = self.send(201, [self.west])["receipt"]
            self.assertEqual(self.pending(), [])
            self.check_state(saved)
            self.send(400, [bad])
            self.assertTrue(self.send(200, [self.west])["replayed"])
            self.check_state(saved)
        print("PASS width resume: east=202 west=400 missing=west corrected=201 "
              "pending=0 bad retry=400 clean retry=200 rows=4 pieces=8")

    def test_process_restart_and_unread_last_reply(self):
        ctx = get_context("spawn")
        reader, writer = ctx.Pipe(duplex=False)
        process = ctx.Process(target=child_server, args=(self.database, self.staging, writer))
        process.start()
        writer.close()
        try:
            with reader:
                self.assertTrue(reader.poll(8))
                self.port = reader.recv()
            self.assertEqual(self.send(200), dict(state="EMPTY", missing=["east", "west"], receipt=None))
            first = self.send(202, [self.east])
            self.assertEqual(first, dict(state="RECEIVING", missing=["west"], receipt=None, replayed=False))
            self.check_state()
            self.assertEqual(len(self.pending()), 1)
        finally:
            if process.is_alive():
                process.terminate()
            process.join(5)
            if process.is_alive():
                process.kill()
                process.join()
            process.close()
        with self.listen():
            self.assertEqual(self.send(200), dict(state="RECEIVING", missing=["west"], receipt=None))
            self.send(None, [self.west], discard=True)
            final = self.send(200)
            self.assertEqual((final["state"], final["missing"]), ("COMMITTED", []))
            self.assertEqual(self.send(200, [self.east]), dict(final, replayed=True))
            self.check_state(final["receipt"])
            self.assertEqual(self.pending(), [])
        print("PASS restart: east 202, server terminated, GET missing west; unread last reply, 1 receipt/4 rows/8 pieces")

    def test_only_verified_whole_parts_count(self):
        with self.listen():
            self.send(404, path=self.route + "?supplier=vendor-B")
            for files in ([self.east, self.east], [self.east, self.west], [("other", self.east[1])],
                          [("supplier", "vendor-B")], [("east", self.west[1])], [("east", b"broken")]):
                self.send(400, files)
            self.send(413, [("east", bytes(256 * 1024))])
            self.assertEqual(self.pending(), [])
            self.send(202, [self.west])
            before = self.pending()
            self.assertTrue(self.send(202, [("west", workbook(list(reversed(WEST))))])["replayed"])
            self.send(400, [("east", workbook(EAST[:1]))])
            self.send(400, [("west", workbook([("123", 4)]))])
            self.assertEqual(self.pending(), before)
            self.check_state()
            receipt = self.send(201, [self.east])["receipt"]
            self.check_state(receipt)
            self.send(400, [("east", workbook(EAST[:1]))])
            self.assertEqual(self.send(200)["receipt"], receipt)
        with self.serve():
            self.assertEqual(self.send(200, [self.west, self.east]), dict(receipt=receipt, replayed=True))
        print("PASS validation: 400/413 leave progress intact; reordered retry preserves first ordinals; full upload replays")

    def test_frozen_plan_and_legacy_writer(self):
        with self.listen():
            self.send(202, [self.east])
        prior = self.pending()
        changed = [("east", EAST), ("west", [("new", 4)])]
        with self.listen(changed):
            self.send(409)
            self.send(409, [("west", workbook(changed[1][1]))])
        with self.serve():
            self.send(409, [self.east, self.west])
            self.send(404)
        self.assertEqual(self.pending(), prior)
        self.check_state()
        with self.listen(list(reversed(PLAN))):
            self.check_state(self.send(201, [self.west])["receipt"])
        with self.listen(changed):
            self.send(409)
        print("PASS plan: change to unreceived part and all-at-once bypass both 409; original plan completes")

    def test_last_row_failure_preserves_prior_parts(self):
        self.db.executescript("""
            CREATE TRIGGER fail_final_row BEFORE INSERT ON shipment_entry
            WHEN NEW.part_id='west' AND NEW.ordinal=2
             AND (SELECT count(*) FROM shipment_entry)=3
             AND (SELECT count(*) FROM shipment_batch)=1
             AND (SELECT count(*) FROM pending_shipment_part)=0
            BEGIN SELECT RAISE(ABORT, 'last row rejected'); END;
        """)
        with self.listen():
            self.send(202, [self.east])
            prior = self.pending()
            self.send(503, [self.west])
            self.assertEqual(self.pending(), prior)
            self.check_state()
            self.assertEqual(self.send(200)["missing"], ["west"])
            self.db.execute("DROP TRIGGER fail_final_row")
            self.check_state(self.send(201, [self.west])["receipt"])
            self.assertEqual(self.pending(), [])
        print("PASS rollback: row 4 failed, 0 receipts/0 entries, east retained; west-only retry 201")

    def race(self, parts):
        def submit(file):
            with closing(HTTPConnection("127.0.0.1", self.port, timeout=8)) as client:
                client.request("POST", self.route, *multipart([file]))
                with client.getresponse() as result:
                    return result.status, json.load(result)

        with ThreadPoolExecutor(max_workers=2) as pool:
            return sorted(pool.map(submit, parts), key=lambda x: x[0])

    def test_two_different_first_parts(self):
        with self.listen(concurrent=True):
            (a, final), (b, partial) = self.race([self.east, self.west])
            self.assertEqual((a, b), (201, 202))
            self.assertIsNone(partial["receipt"])
            self.assertIn(partial["missing"], (["east"], ["west"]))
            self.assertEqual(self.send(200)["receipt"], final["receipt"])
            self.check_state(final["receipt"])
            self.assertEqual(self.pending(), [])
        print("PASS different parts: concurrent first arrivals give 202 + 201; GET committed, no pending rows")

    def test_concurrent_final_posts(self):
        with self.listen():
            self.send(202, [self.east])
        with self.listen(concurrent=True):
            (a, repeated), (b, created) = self.race([self.west, self.west])
            self.assertEqual((a, b), (200, 201))
            self.assertTrue(repeated["replayed"])
            self.assertFalse(created["replayed"])
            self.assertEqual(repeated["receipt"], created["receipt"])
            self.assertEqual(self.send(200)["receipt"], created["receipt"])
            self.check_state(created["receipt"])
            self.assertEqual(self.pending(), [])
        print("PASS concurrent HTTP: two final posts entered together, 201 + 200, same receipt and 4 rows")

    def test_reader_blocks_final_commit(self):
        # DELETE journal: a reader can coexist with writes, but blocks the final exclusive lock.
        journal = self.database.with_name(self.database.name + "-journal")
        with self.listen(), ThreadPoolExecutor(max_workers=1) as pool:
            self.send(202, [self.east])
            self.assertFalse(journal.exists())
            self.db.execute("BEGIN")
            try:
                prior = self.pending()  # Keep the read lock past the writer's two-second timeout.
                self.assertEqual(len(prior), 1)
                request = pool.submit(self.send, 503, [self.west])
                limit = time.monotonic() + 4
                while not journal.exists() and not request.done() and time.monotonic() < limit:
                    time.sleep(0.01)
                self.assertTrue(journal.exists())
                self.check_state()
                request.result(timeout=5)
            finally:
                self.db.rollback()
            self.assertEqual(self.pending(), prior)
            self.check_state()
            self.assertFalse(journal.exists())
            self.assertEqual(self.send(200)["missing"], ["west"])
            self.check_state(self.send(201, [self.west])["receipt"])
        print("PASS reader held: rollback journal observed, final POST 503, east retained, west retry 201")

    def test_staged_rows_revalidated(self):
        with self.listen():
            self.send(202, [self.east])
            prior = self.pending()
            self.db.execute("UPDATE pending_shipment_part SET rows_json=?", (json.dumps([["wrong", 4]]),))
            self.send(503)
            self.send(503, [self.west])
            self.check_state()
            self.db.execute("UPDATE pending_shipment_part SET rows_json=?", (prior[0][-1],))
            self.check_state(self.send(201, [self.west])["receipt"])
        print("PASS damaged progress: equal pieces with wrong ID fail closed; restored rows allow completion")

    def test_supplier_scope_and_waybill_guard(self):
        self.assertTrue(enable_single_batch(self.database, "vendor-A"))
        with self.listen():
            self.send(202, [self.east])
        with self.listen(supplier="vendor-B"):
            self.assertEqual(self.send(200)["state"], "EMPTY")
            self.send(202, [self.west])
        self.assertEqual([p[:3] for p in self.pending()],
                         [("vendor-A", "out-17", "east"), ("vendor-B", "out-17", "west")])
        with self.listen():
            self.check_state(self.send(201, [self.west])["receipt"])
        with self.listen(supplier="vendor-B"):
            self.send(201, [self.east])
        with self.listen(batch="out-18"):
            self.send(202, [self.east])
            self.send(409, [self.west])
            self.assertEqual(self.send(200)["missing"], ["west"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM shipment_batch").fetchone(), (2,))
        self.assertEqual(self.db.execute("SELECT count(*),sum(quantity) FROM shipment_entry").fetchone(), (8, 16))
        print("PASS supplier: shared batch ID kept separate, ownership conflict 409, no third receipt")


if __name__ == "__main__":
    unittest.main(verbosity=2)
