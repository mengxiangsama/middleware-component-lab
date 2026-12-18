"""Real loopback upload, read-back and retry checks using only synthetic files."""
from contextlib import closing, contextmanager
import gc
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from uuid import uuid4
import warnings

from openpyxl import Workbook, load_workbook
from werkzeug.serving import WSGIRequestHandler, make_server

from shipment_http import BatchRequest, shipment_app


EAST = [("000123", 2), ("000123", 2)]
WEST = [("123", 1), ("2127309374354919425-2", 3)]
PLAN = [("east", EAST), ("west", WEST)]
ROUTE = "/batches/out-17"


def workbook(rows):
    with closing(Workbook()) as book, BytesIO() as buffer:
        sheet = book.active
        sheet.title = "shipments"
        sheet.append(["shipment_id", "quantity"])
        for row in rows:
            sheet.append(row)
        book.save(buffer)
        return buffer.getvalue()


def multipart(parts):
    # A list, not a mapping. Emit a separate MIME part even for repeated field names.
    boundary = uuid4().hex
    body = bytearray()
    for field, data in parts:
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"'.encode())
        if isinstance(data, bytes):
            body.extend(b'; filename="dispatch.xlsx"\r\nContent-Type: application/octet-stream')
        else:
            data = data.encode()
        body.extend(b"\r\n\r\n" + data + b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())
    return bytes(body), {"Content-Type": f"multipart/form-data; boundary={boundary}"}


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


class UploadFixture(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(prefix="shipment-check-")))
        self.staging = root / "staging"
        self.staging.mkdir()
        self.database = root / "shipments.sqlite"
        self.db = self.enterContext(closing(sqlite3.connect(self.database, isolation_level=None)))
        self.db.executescript(Path(__file__).with_name("batch.sql").read_text())
        self.east, self.west = [(part, workbook(rows)) for part, rows in PLAN]

    @contextmanager
    def serve(self, plan=PLAN, *, supplier="vendor-A", batch_id="out-17"):
        self.route = f"/batches/{batch_id}"
        app = shipment_app(self.database, self.staging, supplier, batch_id, plan)
        with make_server("127.0.0.1", 0, app, request_handler=QuietHandler) as server:
            self.port = server.server_port
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                yield
            finally:
                server.shutdown()
                thread.join()

    def send(self, expected, parts=None, *, path=None, discard=False):
        if path is None:
            path = self.route
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            if parts is None:
                client.request("GET", path)
            else:
                client.request("POST", path, *multipart(parts))
            if discard:
                return  # Close the socket without waiting for any response.
            with client.getresponse() as result:
                data = json.load(result)
                self.assertEqual(result.status, expected, data)
                self.assertEqual(result.getheader("Cache-Control"), "no-store")
        self.assertEqual(list(self.staging.iterdir()), [])
        return data

    def check_state(self, receipt=None):
        headers = self.db.execute("SELECT * FROM shipment_batch").fetchall()
        rows = self.db.execute("SELECT supplier, batch_id, part_id, ordinal, shipment_id, quantity "
                               "FROM shipment_entry ORDER BY part_id, ordinal").fetchall()
        if receipt is None:
            self.assertEqual((headers, rows), ([], []))
        else:
            self.assertEqual(headers, [("vendor-A", "out-17", receipt["digest"], 2, 4, 8)])
            self.assertEqual(rows, [("vendor-A", "out-17", part, i, ident, qty)
                                    for part, items in PLAN
                                    for i, (ident, qty) in enumerate(items, 1)])


class UploadTest(UploadFixture):
    def test_extra_columns_are_not_a_replay(self):
        # West A:B exactly match the plan. A second quantity and a second table do not.
        with closing(load_workbook(BytesIO(self.west[1]))) as book, BytesIO() as buf:
            sheet = book["shipments"]
            sheet["C1"], sheet["C2"] = "quantity", 99
            sheet.column_dimensions["C"].hidden = True
            book.save(buf)
            duplicate = ("west", buf.getvalue())
        side = ("west", workbook([*WEST, (None, None, "000999", 7)]))
        with self.serve():
            for bad in (duplicate, side):
                self.send(400, [self.east, bad])
                self.send(404)
                self.check_state()
            saved = self.send(201, [self.east, self.west])["receipt"]
            self.check_state(saved)
            self.send(400, [self.east, side])
            self.assertEqual(self.send(200)["receipt"], saved)
            self.assertEqual(self.send(200, [self.west, self.east]),
                             {"receipt": saved, "replayed": True})
            self.check_state(saved)
        print("PASS width HTTP: hidden/side=400 GET=404 rows=0 corrected=201 "
              "bad retry=400 clean retry=200 receipt=1 rows=4 pieces=8")

    def test_repeated_field_is_not_silently_collapsed(self):
        with self.serve():
            for parts in ([self.east, self.east, self.west], [self.east],
                          [self.east, self.west, ("extra", self.west[1])],
                          [self.east, self.west, ("supplier", "vendor-B")],
                          [("east", self.west[1]), ("west", self.east[1])],
                          [self.east, ("west", b"not a workbook")]):
                with self.subTest(fields=[key for key, _ in parts]):
                    self.send(400, parts)
                    self.send(404)
                    self.check_state()
        print("PASS HTTP: duplicate/missing/extra/form/swapped/bad=400, receipts=0 rows=0")

    def test_limits_release_partial_uploads(self):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always", ResourceWarning)
            with self.serve():
                self.send(413, [self.east] * 9)
                self.send(413, [("east", bytes(BatchRequest.max_content_length))])
                self.check_state()
            gc.collect()
        leaks = [w for w in seen if issubclass(w.category, ResourceWarning)]
        self.assertEqual(len(leaks), 0)
        print("PASS HTTP: part/byte limits=413, receipts=0 rows=0, ResourceWarning=0")

    def test_lost_response_and_reordered_retry(self):
        with self.serve():
            self.send(404)
            self.send(None, [self.east, self.west], discard=True)
            saved = self.send(200)["receipt"]
            self.assertEqual((saved["part_count"], saved["row_count"], saved["pieces"]), (2, 4, 8))
            self.check_state(saved)
            retry = self.send(200, [self.west, self.east])
            self.assertEqual(retry, {"receipt": saved, "replayed": True})
            self.send(404, path=ROUTE + "?supplier=vendor-B")
            self.send(404, path="/batches/other")
            self.check_state(saved)
        print("PASS HTTP: client closed unread, GET=200, reversed retry=200, receipt unchanged, 4 rows/8 pieces")

    def test_rollback_and_resubmit(self):
        self.db.executescript("""
            CREATE TRIGGER fail_last BEFORE INSERT ON shipment_entry
            WHEN NEW.part_id = 'west' AND NEW.ordinal = 2
                 AND (SELECT count(*) FROM shipment_entry) = 3
            BEGIN SELECT RAISE(ABORT, 'test failure'); END;
        """)
        with self.serve():
            self.send(503, [self.east, self.west])
            self.send(404)
            self.check_state()
            self.db.execute("DROP TRIGGER fail_last")
            created = self.send(201, [self.east, self.west])
            self.assertFalse(created["replayed"])
            self.assertEqual(created["receipt"], self.send(200)["receipt"])
            self.check_state(created["receipt"])
        print("PASS HTTP: fourth row failed=503, GET=404, 0/0, retry=201, 1 receipt/4 rows/8 pieces")

    def test_changed_plan_cannot_replace_receipt(self):
        with self.serve():
            original = self.send(201, [self.east, self.west])["receipt"]
        with self.serve([("east", WEST), ("west", EAST)]):
            self.send(409, [("east", self.west[1]), ("west", self.east[1])])
            self.assertEqual(self.send(200)["receipt"], original)
            self.check_state(original)
        print("PASS HTTP: changed server plan and matching files=409, original receipt and rows preserved")


if __name__ == "__main__":
    unittest.main(verbosity=2)
