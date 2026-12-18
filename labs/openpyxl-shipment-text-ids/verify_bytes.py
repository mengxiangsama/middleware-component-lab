"""Real XLSX, SQLite and loopback HTTP. Add --large for the 50,000,000-byte case."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection, RemoteDisconnected
from io import BytesIO
import json
from multiprocessing import get_context
from pathlib import Path
import signal
import socket
import sqlite3
import sys
from threading import Barrier, Thread
import time
import unittest

from werkzeug.serving import make_server

from byte_http import byte_app, freeze_file
from register_batch import PendingUpload, describe, enable_single_batch, insert_batch, write_transaction
from verify_http import EAST, WEST, QuietHandler, UploadFixture, workbook


ROWS = EAST + WEST
BOUNDARY = 50_000_000


def serve_first(database, spec, pipe):
    from large_workbook import shipments
    app = byte_app(database, "vendor-A", "out-17", shipments(), spec)
    with make_server("127.0.0.1", 0, app, request_handler=QuietHandler) as server:
        with pipe:
            pipe.send(server.server_port)
        server.serve_forever()


class ByteTest(UploadFixture):
    def setUp(self):
        super().setUp()
        self.db.executescript(Path(__file__).with_name("byte_upload.sql").read_text())
        self.body = workbook(ROWS)
        self.spec = freeze_file(BytesIO(self.body), 1024)
        self.token = None

    @contextmanager
    def listen(self, rows=ROWS, *, supplier="vendor-A", batch="out-17", race=None):
        app = byte_app(self.database, supplier, batch, rows, self.spec)
        gate = Barrier(2, timeout=5)

        def handle(environ, start_response):
            if environ["REQUEST_METHOD"] == "POST" and environ["PATH_INFO"] == race:
                gate.wait()
            return app(environ, start_response)

        with make_server("127.0.0.1", 0, handle, threaded=bool(race),
                         request_handler=QuietHandler) as server:
            self.port = server.server_port
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                yield
            finally:
                server.shutdown()
                thread.join()

    def call(self, expected, *, start=None, body=None, commit=False, short=False, discard=False):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=120)) as client:
            if start is None and not commit:
                client.request("GET", "/file")
            else:
                headers = {"X-Upload-Id": self.token}
                if not commit:
                    headers.update({"X-Offset": str(start), "Content-Type": "application/octet-stream"})
                if short:
                    headers["Content-Length"] = str(self.spec.width)
                client.request("POST", "/commit" if commit else "/file", body or b"", headers)
                if short:
                    client.sock.shutdown(socket.SHUT_WR)
                if discard:
                    return
            with client.getresponse() as result:
                data = json.load(result)
                self.assertIn(result.status, (expected,) if isinstance(expected, int) else expected, data)
                self.assertEqual(result.getheader("Cache-Control"), "no-store")
                return data

    def resume(self, offset):
        state = self.call(200)
        self.assertEqual((state["sha256"], state["length"], state["width"], state["next_offset"]),
                         (self.spec.digest, self.spec.length, self.spec.width, offset))
        if self.token:
            self.assertEqual(state["upload_id"], self.token)
        self.token = state["upload_id"]
        return state

    def transfer(self, source, start=0, stop=None):
        end = stop if stop is not None else self.spec.length
        self.resume(start)
        source.seek(start)
        while start < end:
            block = source.read(self.spec.width)
            result = self.call(202, start=start, body=block)
            self.assertFalse(result["replayed"])
            start += len(block)
            self.assertEqual(start, result["next_offset"])
        self.assertEqual(start, end)
        return self.resume(end)

    def totals(self):
        return self.db.execute("""
            SELECT (SELECT count(*) FROM shipment_block), (SELECT count(*) FROM shipment_batch),
                   count(*), coalesce(sum(quantity),0) FROM shipment_entry
        """).fetchone()

    def test_gap_short_changed_file_and_competing_block(self):
        block = self.body[:1024]
        with self.listen(race="/file"):
            self.resume(0)
            with ThreadPoolExecutor(2) as pool:
                replies = list(pool.map(lambda _: self.call((202, 200), start=0, body=block), range(2)))
            self.assertEqual(sorted(x["replayed"] for x in replies), [False, True])
        with self.listen():
            self.call(409, start=2048, body=self.body[2048:3072])
            self.call(400, start=1, body=block)
            self.call(400, start=0, body=block[1:])
            self.call(400, start=0, body=bytes(1024))
            self.call(413, start=0, body=bytes(1025))
            self.call(409, commit=True)
            self.assertEqual(self.resume(1024)["state"], "RECEIVING")
        with self.listen(supplier="vendor-B"):
            self.assertEqual(self.call(200)["next_offset"], 0)
            self.call(409, start=0, body=block)
        with self.listen(ROWS[::-1] + [("extra", 1)]):
            self.call(409)
        self.assertEqual(self.totals(), (1, 0, 0, 0))
        with self.assertRaises(PendingUpload), write_transaction(self.database) as db:
            parts = {"file": ROWS}
            insert_batch(db, describe("vendor-A", "out-17", parts), parts)
        print("PASS concurrent first block stored once, gap and changed plan rejected, offset=1024")

    def test_ready_rollback_commit_race_and_changed_source(self):
        with self.listen():
            self.assertEqual(self.transfer(BytesIO(self.body))["state"], "READY")
            count = len(self.spec.blocks)
            self.db.execute("""CREATE TRIGGER fail_last BEFORE INSERT ON shipment_entry
                             WHEN NEW.ordinal=4 BEGIN SELECT RAISE(ABORT,'injected'); END""")
            self.call(503, commit=True)
            self.assertEqual(self.totals(), (count, 0, 0, 0))
            self.assertEqual(self.resume(len(self.body))["state"], "READY")
            self.db.execute("DROP TRIGGER fail_last")
        with self.listen(race="/commit"):
            with ThreadPoolExecutor(2) as pool:
                replies = list(pool.map(lambda _: self.call((201, 200), commit=True), range(2)))
            self.assertEqual(sorted(x["replayed"] for x in replies), [False, True])
            self.assertEqual(replies[0]["receipt"], replies[1]["receipt"])
        with self.listen():
            self.assertTrue(self.call(200, start=0, body=self.body[:1024])["replayed"])
            self.call(400, start=0, body=bytes(1024))
            self.assertEqual(self.call(200, commit=True)["receipt"], replies[0]["receipt"])
            self.assertEqual(self.totals(), (0, 1, 4, 8))
        self.spec = freeze_file(BytesIO(workbook(ROWS[::-1])), 1024)
        with self.listen():
            self.call(409)
            self.call(409, start=0, body=self.body[:1024])
        print("PASS row 4 aborted: READY, 0 receipts; retry race: 1 receipt/4 rows/8 pieces, blocks=0")

    def test_cross_batch_rule_keeps_ready_bytes(self):
        enable_single_batch(self.database, "vendor-A")
        with self.listen():
            self.transfer(BytesIO(self.body))
            self.call(201, commit=True)
        self.token = None
        with self.listen(batch="out-18"):
            self.transfer(BytesIO(self.body))
            self.call(409, commit=True)
            self.assertEqual(self.resume(len(self.body))["state"], "READY")
            self.assertEqual(self.totals(), (len(self.spec.blocks), 1, 4, 8))
        print("PASS opt-in single-batch supplier: second file 409, original ledger intact")

    def test_valid_digest_does_not_approve_extra_columns(self):
        body = workbook([*ROWS, (None, None, "000999", 7)])
        self.spec = freeze_file(BytesIO(body), 1024)
        with self.listen():
            self.assertEqual(self.transfer(BytesIO(body))["state"], "READY")
            for _ in range(2):
                self.call(400, commit=True)
                self.assertEqual(self.resume(len(body))["state"], "READY")
                self.assertEqual(self.totals(), (len(self.spec.blocks), 0, 0, 0))
        print("PASS width bytes: matching digest=READY commit twice=400 "
              "blocks retained receipts=0 rows=0")

    def test_matching_bytes_wrong_waybill(self):
        with self.listen(ROWS[:-1] + [("wrong", 3)]):
            self.transfer(BytesIO(self.body))
            self.call(400, commit=True)
            self.assertEqual(self.totals(), (len(self.spec.blocks), 0, 0, 0))
        print("PASS file digest matched but equal-quantity replacement rejected, rows=0")

    def test_damaged_storage_and_missing_identity(self):
        with self.listen():
            self.transfer(BytesIO(self.body))
            self.db.execute("UPDATE shipment_block SET payload=zeroblob(length(payload)) WHERE start_byte=0")
            self.call(503, commit=True)
            self.assertEqual(self.totals()[1:], (0, 0, 0))
            self.db.execute("UPDATE shipment_block SET payload=? WHERE start_byte=0", (self.body[:1024],))
            self.call(201, commit=True)
            self.db.execute("DELETE FROM shipment_file")
            self.call(409)
            self.call(409, commit=True)
        print("PASS damaged stored bytes blocked; receipt without file binding refused")

    def test_unread_commit(self):
        with self.listen():
            self.transfer(BytesIO(self.body))
            self.call(None, commit=True, discard=True)
            until = time.monotonic() + 5
            while self.call(200)["state"] != "COMMITTED":
                self.assertLess(time.monotonic(), until)
                time.sleep(0.01)
            self.assertTrue(self.call(200, commit=True)["replayed"])
            self.assertEqual(self.totals(), (0, 1, 4, 8))
        print("PASS unread commit reply: GET COMMITTED, same receipt on retry")

    def stop_while_writing(self, child, block):
        # Hold a shared lock in DELETE mode. The new writer cannot commit the next block.
        journal = self.database.with_name(self.database.name + "-journal")
        self.assertEqual(self.db.execute("PRAGMA journal_mode").fetchone(), ("delete",))
        self.assertFalse(journal.exists())
        self.db.execute("BEGIN")
        try:
            self.assertEqual(self.totals(), (50, 0, 0, 0))
            with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
                client.request("POST", "/file", block, {
                    "Content-Type": "application/octet-stream", "X-Offset": str(BOUNDARY),
                    "X-Upload-Id": self.token,
                })
                limit = time.monotonic() + 1.5
                while not journal.exists() and time.monotonic() < limit:
                    time.sleep(0.005)
                self.assertTrue(journal.exists())
                child.kill()
                child.join(5)
                self.assertEqual(child.exitcode, -signal.SIGKILL)
                with self.assertRaises((RemoteDisconnected, ConnectionResetError)):
                    client.getresponse()
        finally:
            self.db.rollback()
        self.assertEqual(self.db.execute("PRAGMA quick_check").fetchall(), [("ok",)])
        self.assertEqual(self.totals(), (50, 0, 0, 0))

    def large(self):
        from large_workbook import COUNT, build, shipments
        path = build(self.staging)
        with path.open("rb") as source:
            self.spec = freeze_file(source)
            self.assertGreater(self.spec.length, BOUNDARY + self.spec.width)
            ctx = get_context("spawn")
            reader, writer = ctx.Pipe(duplex=False)
            child = ctx.Process(target=serve_first, args=(self.database, self.spec, writer))
            child.start()
            writer.close()
            try:
                with reader:
                    self.assertTrue(reader.poll(30))
                    self.port = reader.recv()
                self.transfer(source, stop=BOUNDARY)
                self.call(400, start=BOUNDARY, body=source.read(12345), short=True)
                self.assertEqual(self.resume(BOUNDARY)["state"], "RECEIVING")
                source.seek(BOUNDARY)
                self.stop_while_writing(child, source.read(self.spec.width))
            finally:
                if child.is_alive():
                    child.kill()
                child.join(10)
                self.assertFalse(child.is_alive())
                child.close()
            print("PASS short body=12345, SIGKILL during next block, stored=50000000, receipts=0")
            with self.listen(shipments()):
                self.assertEqual(self.transfer(source, start=BOUNDARY)["state"], "READY")
                self.assertEqual(self.totals(), (len(self.spec.blocks), 0, 0, 0))
                print(f"PASS restart offset={BOUNDARY}, remaining={self.spec.length-BOUNDARY}, READY")
                receipt = self.call(201, commit=True)["receipt"]
                self.assertEqual(self.call(200, commit=True)["receipt"], receipt)
                self.assertEqual(self.resume(self.spec.length)["state"], "COMMITTED")
                self.assertEqual(self.totals(), (0, 1, COUNT, 840000))
                actual = self.db.execute("SELECT shipment_id, quantity FROM shipment_entry ORDER BY ordinal")
                self.assertTrue(all(a == b for a, b in zip(actual, shipments(), strict=True)))
                print(f"PASS COMMITTED blocks=0 receipts=1 rows={COUNT} pieces=840000, every ID checked")


if __name__ == "__main__":
    if "--large" in sys.argv:
        sys.argv.remove("--large")
        ByteTest.test_large = ByteTest.large
    unittest.main(verbosity=2)
