"""Real HTTP requests, XLSX workbooks and independent SQLite transactions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection, RemoteDisconnected
import json
from multiprocessing import get_context
from pathlib import Path
import signal
import sqlite3
from threading import Event, Thread
import time
import unittest

from werkzeug.serving import make_server

from register_batch import UploadCancelled, write_transaction
from resume_http import resume_app
from verify_http import EAST, PLAN, QuietHandler, UploadFixture, multipart, workbook
from verify_resume import child_server


def cancel_server(database, staging, pipe):
    app = resume_app(database, staging, "vendor-A", "out-17", PLAN, allow_cancel=True)

    def handler(environ, start_response):
        def before_headers(status, headers, exc_info=None):
            # WSGI is called only after write_transaction has returned. No bytes sent yet.
            pipe.send(status)
            pipe.recv()  # Parent stops only this process, without releasing the response.
            return start_response(status, headers, exc_info)
        return app(environ, before_headers)

    with pipe, make_server("127.0.0.1", 0, handler, request_handler=QuietHandler) as server:
        pipe.send(server.server_port)
        server.handle_request()


class CancelFixture(UploadFixture):
    def setUp(self):
        super().setUp()
        self.db.executescript(Path(__file__).with_name("resume.sql").read_text())
        self.route = "/uploads/out-17"
        self.assertEqual(self.db.execute("PRAGMA journal_mode").fetchone(), ("delete",))

    def migrate(self):
        self.db.executescript(Path(__file__).with_name("cancel.sql").read_text())

    @contextmanager
    def listen(self, *, plan=PLAN, supplier="vendor-A", allowed=True, arrivals=None):
        self.route = "/uploads/out-17"
        app = resume_app(self.database, self.staging, supplier, "out-17", plan, allow_cancel=allowed)

        def handler(environ, start_response):
            method = environ["REQUEST_METHOD"]
            if arrivals and method in arrivals:
                arrivals[method].set()
            return app(environ, start_response)

        with make_server("127.0.0.1", 0, handler, threaded=bool(arrivals),
                         request_handler=QuietHandler) as server:
            self.port = server.server_port
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                yield
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(list(self.staging.iterdir()), [])

    def request(self, method, expected, version=None, *, body=None, path=None):
        headers = {"X-Upload-Version": version} if version is not None else {}
        if method == "POST":
            body, headers = multipart([self.west])
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=7)) as client:
            client.request(method, path or self.route, body, headers)
            if expected is None:
                return  # Intentionally do not read the reply.
            with client.getresponse() as response:
                payload = json.load(response)
                self.assertEqual(response.status, expected, payload)
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                return payload

    def counts(self, supplier="vendor-A"):
        return tuple(self.db.execute(
            f"SELECT count(*) FROM {table} WHERE supplier=? AND batch_id='out-17'", (supplier,)
        ).fetchone()[0] for table in ("pending_shipment_part", "cancelled_shipment_upload",
                                      "shipment_batch", "shipment_entry"))

    def start(self):
        self.send(202, [self.east])
        progress = self.send(200)
        self.assertEqual(progress["state"], "RECEIVING")
        self.assertEqual(len(progress["version"]), 64)
        return progress["version"]


class CancelTest(CancelFixture):
    def test_delete_only_is_not_cancellation(self):
        with self.listen(allowed=False):
            self.send(202, [self.east])
            # Negative control on a disposable, pre-migration database.
            self.assertEqual(self.db.execute("DELETE FROM pending_shipment_part").rowcount, 1)
            self.assertEqual(self.send(200)["state"], "EMPTY")
        with self.serve():
            self.check_state(self.send(201, [self.east, self.west])["receipt"])
        print("PASS unsafe delete: EMPTY, late full upload 201, 1 receipt/4 rows/8 pieces")

    def test_existing_progress_lost_reply_and_restart(self):
        with self.listen(allowed=False):
            self.send(202, [self.east])
            self.request("DELETE", 405)
        self.migrate()
        with self.listen():
            version = self.send(200)["version"]
            self.request("DELETE", None, version)
            cancelled = self.send(200)
            self.assertEqual(cancelled, dict(state="CANCELLED", receipt=None, missing=[], removed_parts=1))
            self.assertEqual(self.request("DELETE", 200, version), dict(cancelled, replayed=True))
            self.request("DELETE", 409, "0" * 64)
            self.send(409, [self.west])
            self.send(409, [self.east])

        # A fresh application process without DELETE permission must still see the tombstone.
        ctx = get_context("spawn")
        reader, writer = ctx.Pipe(duplex=False)
        process = ctx.Process(target=child_server, args=(self.database, self.staging, writer))
        process.start()
        writer.close()
        try:
            with reader:
                self.assertTrue(reader.poll(8))
                self.port = reader.recv()
            self.assertEqual(self.send(200), cancelled)
            self.send(409, [self.west])
            self.request("DELETE", 405, version)
        finally:
            if process.is_alive():
                process.terminate()
            process.join(5)
            if process.is_alive():
                process.kill()
                process.join()
            process.close()
        with self.serve():
            self.assertEqual(self.send(409, [self.east, self.west])["error"], "upload cancelled")
            self.send(404)
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        print("PASS unread DELETE: replay 200, fresh process CANCELLED, late parts/full 409, counts=0/1/0/0")

    def test_changed_progress_and_supplier(self):
        self.migrate()
        north = ("north", workbook([("n1", 2)]))
        plan = PLAN + [("north", [("n1", 2)])]
        with self.listen(plan=plan):
            first = self.start()
            self.send(202, [north])
            self.request("DELETE", 409, first)
            self.assertEqual(self.counts(), (2, 0, 0, 0))
            second = self.send(200)["version"]
            self.assertNotEqual(first, second)
            self.assertTrue(self.send(202, [north])["replayed"])
            self.assertEqual(self.send(200)["version"], second)
        with self.listen(plan=[("east", EAST), ("west", [("new", 4)]), plan[2]]):
            self.request("DELETE", 409, second)
        with self.listen(plan=plan, supplier="vendor-B"):
            other = self.start()
            self.send(202, [north])
            self.request("DELETE", 409, second)
            self.assertNotEqual(self.send(200)["version"], second)
            self.assertNotEqual(first, other)
        with self.listen(plan=plan):
            result = self.request("DELETE", 200, second)
            self.assertEqual(result["removed_parts"], 2)
            self.assertFalse(result["replayed"])
        with self.listen(plan=plan, supplier="vendor-B"):
            self.assertEqual(self.send(201, [self.west])["receipt"]["pieces"], 10)
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        self.assertEqual(self.counts("vendor-B"), (0, 0, 1, 5))
        print("PASS scope: stale view/changed plan/other supplier token 409, removed=2, B committed 5 rows")

    def stop_during_cancel(self, version, *, committed):
        ctx = get_context("spawn")
        parent, child = ctx.Pipe()
        worker = ctx.Process(target=cancel_server, args=(self.database, self.staging, child))
        worker.start()
        child.close()
        try:
            with parent:
                self.assertTrue(parent.poll(8))
                port = parent.recv()
                journal = self.database.with_name(self.database.name + "-journal")
                with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as client:
                    if not committed:
                        self.assertFalse(journal.exists())
                        self.db.execute("BEGIN")
                        self.assertEqual(self.counts(), (1, 0, 0, 0))
                    client.request("DELETE", self.route, headers={"X-Upload-Version": version})
                    if committed:
                        self.assertTrue(parent.poll(5))
                        self.assertEqual(parent.recv(), "200 OK")
                        self.assertEqual(self.counts(), (0, 1, 0, 0))
                    else:
                        # In DELETE journal mode our open reader prevents COMMIT.
                        deadline = time.monotonic() + 1.5
                        while not journal.exists() and time.monotonic() < deadline:
                            time.sleep(0.005)
                        self.assertTrue(journal.exists())
                        self.assertFalse(parent.poll())
                    worker.kill()
                    worker.join(5)
                    self.assertEqual(worker.exitcode, -signal.SIGKILL)
                    with self.assertRaises((RemoteDisconnected, ConnectionResetError)):
                        client.getresponse()
        finally:
            self.db.rollback()
            if worker.is_alive():
                worker.kill()
            worker.join(5)
            worker.close()
        with closing(sqlite3.connect(self.database)) as observer:
            self.assertEqual(observer.execute("PRAGMA quick_check").fetchall(), [("ok",)])

    def test_service_exit_on_both_sides_of_commit(self):
        self.migrate()
        with self.listen():
            version = self.start()
        self.stop_during_cancel(version, committed=False)
        self.assertEqual(self.counts(), (1, 0, 0, 0))
        with self.listen():
            self.assertEqual(self.send(200)["version"], version)
        self.stop_during_cancel(version, committed=True)
        with self.listen():
            self.assertEqual(self.send(200)["state"], "CANCELLED")
            self.assertTrue(self.request("DELETE", 200, version)["replayed"])
            self.assertEqual(self.counts(), (0, 1, 0, 0))
        print("PASS SIGKILL: before commit RECEIVING, after commit before headers CANCELLED, retry replayed")

    def test_cancel_rollback(self):
        self.migrate()
        with self.listen():
            version = self.start()
            self.db.executescript("""
                CREATE TRIGGER reject_cleanup AFTER DELETE ON pending_shipment_part
                WHEN EXISTS (SELECT 1 FROM cancelled_shipment_upload)
                BEGIN SELECT RAISE(ABORT, 'cleanup rejected'); END;
            """)
            self.request("DELETE", 503, version)
            self.assertEqual(self.counts(), (1, 0, 0, 0))
            self.assertEqual(self.send(200)["version"], version)
            self.db.execute("DROP TRIGGER reject_cleanup")
            self.request("DELETE", 200, version)
            self.assertEqual(self.counts(), (0, 1, 0, 0))
        print("PASS rollback: cleanup failed 503, counts=1/0/0/0, reviewed retry 200")

    def test_block_older_writers(self):
        self.migrate()
        with self.listen():
            version = self.start()
            part = self.db.execute("SELECT * FROM pending_shipment_part").fetchone()
            self.request("DELETE", 200, version)
        with self.assertRaises(UploadCancelled):
            with write_transaction(self.database) as db:
                db.execute("INSERT INTO pending_shipment_part VALUES (?,?,?,?,?)", part)
        with self.assertRaises(UploadCancelled):
            with write_transaction(self.database) as db:
                db.execute("INSERT INTO shipment_batch VALUES (?,?,?,?,?,?)",
                           ("vendor-A", "out-17", part[3], 2, 4, 8))
        with self.listen(plan=[("east", EAST), ("west", [("revised", 1)])]):
            self.send(409, [self.east])
            self.send(409)
        with self.serve():
            self.send(409, [self.east, self.west])
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        self.db.execute("DROP TRIGGER block_cancelled_batch")
        with self.serve():
            self.send(503, [self.east, self.west])
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        print("PASS reservation: both direct inserts blocked, revised/full 409, missing batch guard 503")

    def test_missing_guard_and_inputs(self):
        with self.listen():
            self.send(503)
            self.send(503, [self.east])
        self.migrate()
        with self.listen():
            self.request("DELETE", 409, "0" * 64)
            version = self.start()
            self.request("DELETE", 400)
            self.request("DELETE", 400, version, body=b"unexpected")
            self.request("DELETE", 404, version, path=self.route + "?supplier=vendor-B")
            self.db.execute("DROP TRIGGER block_cancelled_part")
            self.request("DELETE", 503, version)
            self.assertEqual(self.counts(), (1, 0, 0, 0))
        print("PASS safeguards: missing migration/guard 503, empty 409, invalid input 400/404, progress intact")

    def race(self, first):
        self.migrate()
        second = "POST" if first == "DELETE" else "DELETE"
        arrivals = {"POST": Event(), "DELETE": Event()}
        outcomes = {first: 200 if first == "DELETE" else 201, second: 409}
        journal = self.database.with_name(self.database.name + "-journal")
        with self.listen(arrivals=arrivals), ThreadPoolExecutor(max_workers=2) as pool:
            version = self.start()
            for event in arrivals.values():
                event.clear()
            self.assertFalse(journal.exists())
            # Pin a reader until the leading writer has journaled changes and the other
            # request has entered WSGI. Avoid guessing the winner from thread start order.
            self.db.execute("BEGIN")
            try:
                self.assertEqual(self.counts(), (1, 0, 0, 0))
                leader = pool.submit(self.request, first, outcomes[first], version)
                deadline = time.monotonic() + 1.5
                while not journal.exists() and not leader.done() and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertTrue(journal.exists())
                follower = pool.submit(self.request, second, outcomes[second], version)
                self.assertTrue(arrivals[second].wait(1))
                self.assertFalse(leader.done())
                self.assertEqual(self.counts(), (1, 0, 0, 0))
            finally:
                self.db.rollback()
            success = leader.result(timeout=6)
            follower.result(timeout=6)
            final = self.send(200)
            if first == "DELETE":
                self.assertEqual(final["state"], "CANCELLED")
                self.assertEqual(self.counts(), (0, 1, 0, 0))
            else:
                self.assertEqual(final["state"], "COMMITTED")
                self.assertEqual(self.counts(), (0, 0, 1, 4))
                self.check_state(success["receipt"])
                self.assertEqual(final["receipt"], success["receipt"])
            self.assertFalse(journal.exists())

    def test_cancel_wins(self):
        self.race("DELETE")
        print("PASS cancel first: DELETE 200, last POST 409, CANCELLED 0/1/0/0")

    def test_final_wins(self):
        self.race("POST")
        print("PASS last part first: POST 201, DELETE 409, COMMITTED 0/0/1/4, 8 pieces")


if __name__ == "__main__":
    unittest.main(verbosity=2)
