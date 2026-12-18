"""Synthetic webhooks and query replies against a real temporary SQLite database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from roster_tickets import PROOF, TARGET, UNKNOWN, reconcile, record


def alert(status, started="first", instance="orders-b"):
    labels = {"alertname": TARGET, "instance": instance, "severity": "page"}
    if instance is None:
        labels = {"alertname": UNKNOWN, "severity": "page"}
    return {"status": status, "startsAt": started, "labels": labels}


def message(*alerts):
    return {"receiver": "orders-webhook", "truncatedAlerts": 0, "alerts": alerts}


def query(*stamps, **extra):
    rows = [{"metric": {"__name__": PROOF, "instance": "orders-b"},
             "value": [110, str(stamp)]} for stamp in stamps]
    return {"status": "success", "data": {"resultType": "vector", "result": rows}, **extra}


class TestReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "review.sqlite"

    def record(self, *alerts, source="one", now=100):
        with patch("roster_tickets.time.time", return_value=now):
            record(self.path, source, message(*alerts))

    def check(self, payload):
        with (patch("roster_tickets.time.time", return_value=110),
              patch("roster_tickets.build_opener") as opener):
            opener.return_value.open.return_value = BytesIO(json.dumps(payload).encode())
            return reconcile(self.path, "one", "unused")

    def rows(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""SELECT source,instance,started,state,review_after,successful_scrape
                                 FROM roster_incident ORDER BY source,instance,started""").fetchall()

    def test_scrape_time_not_query_time(self):
        self.record(alert("resolved"))
        self.record(alert("firing"), alert("resolved"), now=109)
        for payload in (query(), query(99), query(100), query(104.99), query(111)):
            self.assertEqual(self.check(payload), 0)
        self.assertEqual(self.check(query(105)), 1)
        self.assertEqual(self.rows(), [("one", "orders-b", "first", "closed", 100, 105)])

    def test_not_after_review(self):
        self.record(alert("resolved"), now=109)
        for stamp in (108, 109):
            self.assertEqual(self.check(query(stamp)), 0)
        self.assertEqual(self.check(query(110)), 1)

    def test_source_instance_and_episode(self):
        self.record(alert("firing"), alert("firing", "second"),
                    alert("resolved", instance="orders-c"))
        self.record(alert("resolved"), source="two")
        self.record(alert("resolved"), alert("firing"))
        self.assertEqual(self.check(query(108)), 1)
        self.record(alert("firing"), alert("resolved"), now=111)
        self.assertEqual(self.rows(), [
            ("one", "orders-b", "first", "closed", 100, 108),
            ("one", "orders-b", "second", "open", None, None),
            ("one", "orders-c", "first", "review", 100, None),
            ("two", "orders-b", "first", "review", 100, None)])

    def test_ambiguous_and_unavailable(self):
        self.record(alert("resolved"))
        original = self.rows()
        for payload in (query(110, warnings=["partial"]), query(107, 110),
                        query("NaN"), query("Inf")):
            with self.assertRaises(ValueError):
                self.check(payload)
        with (patch("roster_tickets.confirmed", side_effect=TimeoutError),
              self.assertRaises(TimeoutError)):
            reconcile(self.path, "one", "unreachable")
        self.assertEqual(self.rows(), original)

    def test_roster_end_does_not_close_target(self):
        self.record(alert("resolved"), alert("resolved", instance=None))
        self.record(alert("firing", instance=None))
        self.assertEqual([x[3] for x in self.rows()], ["ended", "review"])
        self.assertEqual(self.check(query()), 0)

    def test_atomic_and_truncated(self):
        self.record(alert("firing"))
        original = self.rows()
        with self.assertRaises(ValueError):
            self.record(alert("resolved"), alert("invalid"))
        with self.assertRaises(ValueError):
            record(self.path, "one", dict(message(alert("resolved")), truncatedAlerts=1))
        self.assertEqual(self.rows(), original)

    def test_concurrent_rechecks(self):
        self.record(alert("resolved"))
        gate = Barrier(8, timeout=5)

        def run(_):
            gate.wait()
            return reconcile(self.path, "one", "unused")

        with (patch("roster_tickets.confirmed", return_value={"orders-b": 108}),
              patch("roster_tickets.time.time", return_value=110),
              ThreadPoolExecutor(8) as pool):
            self.assertEqual(sum(pool.map(run, range(8))), 1)
        self.assertEqual(self.rows()[0][3:], ("closed", 100, 108))


if __name__ == "__main__":
    unittest.main(verbosity=2)
