from datetime import date, datetime
import sqlite3
import unittest

from shipment_day import read_shipments, utc_epoch_bounds


def epoch(utc: str) -> int:
    return int(datetime.fromisoformat(utc).timestamp())


class ShipmentDayTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE shipment (
                id TEXT PRIMARY KEY,
                warehouse TEXT NOT NULL,
                shipped_at INTEGER NOT NULL,
                freight_cents INTEGER NOT NULL
            );
            CREATE INDEX shipment_day_idx ON shipment (warehouse, shipped_at, id);
        """)

    def insert(self, entries):
        self.db.executemany(
            "INSERT INTO shipment VALUES (?, ?, ?, ?)",
            [(key, warehouse, epoch(utc), cents) for key, warehouse, utc, cents in entries],
        )

    def test_shanghai_month_end_and_warehouse_filter(self):
        self.insert([
            ("previous", "SHA", "2026-11-30T15:59:59+00:00", 900),
            ("start", "SHA", "2026-11-30T16:00:00+00:00", 120),
            ("other", "LAX", "2026-11-30T16:00:00+00:00", 800),
            ("last", "SHA", "2026-12-01T15:59:59+00:00", 80),
            ("next", "SHA", "2026-12-01T16:00:00+00:00", 700),
        ])
        start, end = utc_epoch_bounds(date(2026, 12, 1), "Asia/Shanghai")
        self.assertEqual((start, end), (1796054400, 1796140800))
        self.assertEqual(read_shipments(self.db, "SHA", start, end),
                         [("start", 120), ("last", 80)])
        self.assertEqual(read_shipments(self.db, "SHA", end, end + 1), [("next", 700)])

    def test_short_day_fixed_24_hours_includes_tomorrows_shipment(self):
        self.insert([
            ("spring-last", "LAX", "2026-03-09T06:59:59+00:00", 100),
            ("spring-next", "LAX", "2026-03-09T07:00:00+00:00", 150),
        ])
        start, end = utc_epoch_bounds(date(2026, 3, 8), "America/Los_Angeles")
        self.assertEqual(start, epoch("2026-03-08T08:00:00+00:00"))
        self.assertEqual(end - start, 23 * 3600)
        self.assertEqual(read_shipments(self.db, "LAX", start, end), [("spring-last", 100)])
        self.assertEqual(read_shipments(self.db, "LAX", start, start + 86400),
                         [("spring-last", 100), ("spring-next", 150)])

    def test_long_day_fixed_24_hours_misses_shipment(self):
        self.insert([
            ("fall-first-0130", "LAX", "2026-11-01T08:30:00+00:00", 120),
            ("fall-second-0130", "LAX", "2026-11-01T09:30:00+00:00", 90),
            ("fall-last", "LAX", "2026-11-02T07:59:59+00:00", 80),
            ("fall-next", "LAX", "2026-11-02T08:00:00+00:00", 150),
        ])
        start, end = utc_epoch_bounds(date(2026, 11, 1), "America/Los_Angeles")
        self.assertEqual(start, epoch("2026-11-01T07:00:00+00:00"))
        self.assertEqual(end - start, 25 * 3600)
        self.assertEqual(read_shipments(self.db, "LAX", start, end),
                         [("fall-first-0130", 120), ("fall-second-0130", 90), ("fall-last", 80)])
        self.assertEqual(read_shipments(self.db, "LAX", start, start + 86400),
                         [("fall-first-0130", 120), ("fall-second-0130", 90)])
