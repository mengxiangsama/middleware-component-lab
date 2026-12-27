"""Real SQLite writer contention and a loopback target, without a monitoring stack."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sqlite3
import tempfile
from threading import Event, Thread
import time
import unittest

from watchdog_tickets import Tickets


class Target(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(self.server.status)
        self.send_header("X-Lab-Instance-UID", "pod-A")
        self.end_headers()


def observe(server):
    with closing(HTTPConnection(*server.server_address, timeout=2)) as connection:
        connection.request("GET", "/ready")
        with connection.getresponse() as response:
            response.read()
            return response.status, response.getheader("X-Lab-Instance-UID")


class ClosureTest(unittest.TestCase):
    @contextmanager
    def running_target(self):
        with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Target) as server:
            server.status = 200
            thread = Thread(target=server.serve_forever, args=(0.05,))
            thread.start()
            try:
                yield server, Path(tmp) / "tickets.db"
            finally:
                server.shutdown()
                thread.join()

    def test_new_failure_supersedes_recent_success(self):
        with self.running_target() as (server, path):
            target = f"127.0.0.1:{server.server_port}"
            tickets = Tickets(path, target, "pod-A")
            tickets.receipt({"labels": {"job": "orders", "instance": target, "monitor": "orders-lab"},
                             "startsAt": "2026-12-27T01:00:00Z", "status": "firing"}, time.monotonic())
            earlier = tickets.begin_probe(1)
            success = observe(server)
            self.assertEqual(success, (200, "pod-A"))
            server.status = 503
            later = tickets.begin_probe(1)
            failure = observe(server)
            self.assertEqual(failure, (503, "pod-A"))
            self.assertFalse(tickets.accept_probe(later, target, *failure))
            closed = tickets.accept_probe(earlier, target, *success)
            self.assertLess(time.monotonic() - earlier.started, 4)
            print(f"new=503 delayed=200 age<4 closed={closed}")
            self.assertFalse(closed)
            self.assertEqual(tickets.rows(), [(1, 0)])

            # Even if another handler has yet to report, its registration wins.
            server.status = 200
            pending = tickets.begin_probe(1)
            result = observe(server)
            other = Tickets(path, target, "pod-A")
            latest = other.begin_probe(1)
            self.assertFalse(tickets.accept_probe(pending, target, *result))
            self.assertTrue(other.accept_probe(latest, target, *observe(server)))
            self.assertEqual(tickets.rows(), [(1, 1)])
            self.assertIsNone(tickets.begin_probe(1))
            print("other_pending=open latest200=closed")

    def test_probe_expires_while_waiting_for_writer(self):
        with self.running_target() as (server, path):
            self.exercise(server, path)

    def exercise(self, server, path):
        target = "127.0.0.1:" + str(server.server_port)
        tickets = Tickets(path, target, "pod-A")
        event = {"labels": {"job": "orders", "instance": target, "monitor": "orders-lab"},
                 "startsAt": "2026-12-27T00:00:00Z", "status": "firing"}
        tickets.receipt(event, time.monotonic())
        probe = tickets.begin_probe(1)
        status, uid = observe(server)
        self.assertEqual((status, uid), (200, "pod-A"))
        entered = Event()

        def attempt():
            entered.set()
            return tickets.accept_probe(probe, target, status, uid)

        with ThreadPoolExecutor(max_workers=1) as pool, closing(sqlite3.connect(path)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            result = pool.submit(attempt)
            self.assertTrue(entered.wait(1))
            self.assertLess(time.monotonic() - probe.started, 1)
            server.status = 503
            self.assertEqual(observe(server)[0], 503)
            time.sleep(4.15)
            self.assertFalse(result.done())
            writer.rollback()
            closed = result.result(timeout=3)
        print(f"SQLite {sqlite3.sqlite_version} first=200 now=503 age>4 closed={closed}")
        self.assertFalse(closed)
        self.assertEqual(tickets.rows(), [(1, 0)])
        self.assertFalse(tickets.accept_probe(tickets.begin_probe(1), target, *observe(server)))
        server.status = 200
        previous = tickets.begin_probe(1)
        tickets = Tickets(path, target, "pod-A")
        self.assertFalse(tickets.accept_probe(previous, target, *observe(server)))
        fresh = tickets.begin_probe(1)
        self.assertFalse(tickets.accept_probe(fresh, target, 200, "pod-B"))
        self.assertTrue(tickets.accept_probe(fresh, target, *observe(server)))
        self.assertFalse(tickets.accept_probe(fresh, target, 200, uid))
        tickets.receipt(event, time.monotonic())
        self.assertEqual(tickets.rows(), [(1, 1)])
        print("retry503=open wrongUID=open fresh200=closed repeat=ignored")


if __name__ == "__main__":
    unittest.main()
