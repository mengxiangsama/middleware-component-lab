"""Local SQLite tests with constructed deliveries, independent of the live demo."""
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from tickets import record


def item(instance="orders-a", status="firing", start="2026-12-18T01:00:00Z"):
    labels = dict(alertname="OrdersScrapeUnconfirmed", job="orders", instance=instance)
    return dict(labels=labels, startsAt=start, status=status)


def batch(*items):
    return dict(receiver="orders-webhook", truncatedAlerts=0, alerts=list(items),
                status="firing" if any(x["status"] == "firing" for x in items) else "resolved")


class TicketTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "local.db"

    def states(self):
        with closing(sqlite3.connect(self.db)) as db:
            return sorted(db.execute("SELECT source, state FROM incidents"))

    def test_parallel_commit(self):
        barrier = threading.Barrier(8, timeout=10)

        def deliver(_):
            barrier.wait()
            return record(self.db, "prod", batch(item()))

        with ThreadPoolExecutor(max_workers=8) as workers:
            results = list(workers.map(deliver, range(8)))
        self.assertCountEqual(results, [(1, 0)] + [(0, 0)] * 7)
        self.assertEqual(self.states(), [("prod", "open")])

    def test_mixed_group_and_distinct_source(self):
        self.assertEqual(record(self.db, "prod", batch(item())), (1, 0))
        self.assertEqual(record(self.db, "test", batch(item())), (1, 0))
        recover = item(status="resolved")
        recover["labels"] = dict(reversed(list(recover["labels"].items())))
        group = batch(recover, item("orders-b"))
        self.assertEqual(record(self.db, "prod", group), (1, 1))
        self.assertEqual(record(self.db, "prod", group), (0, 0))
        self.assertEqual(self.states(), [("prod", "closed"), ("prod", "open"), ("test", "open")])
        self.assertEqual(record(self.db, "prod", batch(item("orders-b", "resolved"))), (0, 1))

    def test_recovery_before_firing_and_recurrence(self):
        self.assertEqual(record(self.db, "prod", batch(item(status="resolved"))), (0, 0))
        self.assertEqual(record(self.db, "prod", batch(item())), (0, 0))
        second = item(start="2026-12-18T01:12:00Z")
        self.assertEqual(record(self.db, "prod", batch(second)), (1, 0))
        self.assertEqual(record(self.db, "prod", batch(item(status="resolved"))), (0, 0))
        self.assertEqual(self.states(), [("prod", "open"), ("prod", "resolved_first")])

    def test_truncated_and_invalid_batch(self):
        record(self.db, "prod", batch(item()))
        partial = batch(item(status="resolved"))
        partial["truncatedAlerts"] = 1
        for message in (partial, batch(item(status="resolved"), item("orders-b", "unknown"))):
            with self.assertRaises(ValueError):
                record(self.db, "prod", message)
            self.assertEqual(self.states(), [("prod", "open")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
