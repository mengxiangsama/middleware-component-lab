from http.server import BaseHTTPRequestHandler, HTTPServer
import tempfile
from pathlib import Path
from threading import Thread
import unittest

from refresh import refresh, Rejected

OLD = b"shipment_id,freight_cents\nS-101,1299\n"
NEW = b"shipment_id,freight_cents\nS-102,2099\n"


class Feed(BaseHTTPRequestHandler):
    def do_GET(self):
        status, body, extra = {
            "/down": (503, b'{"error":"upstream unavailable"}', 0),
            "/partial": (200, NEW, 24),
            "/wrong": (200, b'{"error":"not ready"}', 0),
            "/redirect": (302, b'', 0),
            "/good": (200, NEW, 0),
        }.get(self.path, (404, b'', 0))
        self.send_response(status)
        self.send_header("Content-Length", str(len(body) + extra))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class RefreshTest(unittest.TestCase):
    def test_only_full_valid_200_can_replace_previous_report(self):
        with HTTPServer(("127.0.0.1", 0), Feed) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                self.exercise(f"http://127.0.0.1:{server.server_port}")
            finally:
                server.shutdown()
                thread.join(timeout=2)
                self.assertFalse(thread.is_alive())

    def exercise(self, url):
        with tempfile.TemporaryDirectory() as scratch:
            report = Path(scratch) / "current.csv"
            report.write_bytes(OLD)
            cases = [
                ("/down", "HTTP 503, curl 22"),
                ("/partial", "HTTP 200, curl 18"),
                ("/wrong", "unexpected CSV header"),
                ("/redirect", "HTTP 302, curl 0"),
            ]
            for route, evidence in cases:
                with self.subTest(route=route):
                    with self.assertRaisesRegex(Rejected, evidence):
                        refresh(url + route, report)
                    self.assertEqual(report.read_bytes(), OLD)
                    self.assertEqual(list(report.parent.iterdir()), [report])
            refresh(url + "/good", report)
            self.assertEqual(report.read_bytes(), NEW)
            self.assertEqual(list(report.parent.iterdir()), [report])


if __name__ == "__main__":
    unittest.main(verbosity=2)
