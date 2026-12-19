import unittest
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from booking_time import BookingTimeError, occupancy, resolve, utc_candidates


LA = "America/Los_Angeles"
SH = "Asia/Shanghai"


class BookingTimeTests(unittest.TestCase):
    def test_missing_hour(self):
        local = datetime(2026, 3, 8, 2, 30)
        guessed = local.replace(tzinfo=ZoneInfo(LA)).astimezone(UTC)
        self.assertEqual(guessed.isoformat(), "2026-03-08T10:30:00+00:00")
        self.assertEqual(guessed.astimezone(ZoneInfo(LA)).hour, 3)
        self.assertEqual(utc_candidates(local, LA), ())
        for offset in (None, timedelta(hours=-7), timedelta(hours=-8)):
            with self.subTest(offset=offset), self.assertRaisesRegex(BookingTimeError, "nonexistent"):
                occupancy(local, LA, 30, offset)

    def test_repeated_hour(self):
        local = datetime(2026, 11, 1, 1, 30)
        with self.assertRaisesRegex(BookingTimeError, "ambiguous"):
            occupancy(local, LA, 30)
        with self.assertRaisesRegex(BookingTimeError, "offset"):
            occupancy(local, LA, 30, timedelta(hours=-6))
        first = occupancy(local, LA, 30, timedelta(hours=-7))
        second = occupancy(local, LA, 30, timedelta(hours=-8))
        self.assertEqual(tuple(x.hour for x in first), (8, 9))
        self.assertEqual(tuple(x.hour for x in second), (9, 10))
        self.assertEqual((first[0].minute, first[1].minute), (30, 0))
        self.assertEqual((second[0].minute, second[1].minute), (30, 0))
        self.assertLess(first[1], second[0])
        self.assertEqual(first[1] - first[0], timedelta(minutes=30))
        self.assertEqual(first[1].astimezone(ZoneInfo(LA)).isoformat(), "2026-11-01T01:00:00-08:00")

    def test_ordinary_and_adjacent(self):
        a = occupancy(datetime(2026, 11, 1, 9), SH, 30)
        b = occupancy(datetime(2026, 11, 1, 9, 30), SH, 30)
        self.assertEqual(a[0].isoformat(), "2026-11-01T01:00:00+00:00")
        self.assertEqual(a[1], b[0])
        self.assertIs(a[0].tzinfo, UTC)
        with self.assertRaisesRegex(BookingTimeError, "offset"):
            resolve(datetime(2026, 11, 1, 9), SH, timedelta(hours=7))
        with self.assertRaisesRegex(BookingTimeError, "naive"):
            resolve(a[0], SH)
        with self.assertRaisesRegex(BookingTimeError, "positive"):
            occupancy(datetime(2026, 11, 1, 9), SH, 0)


if __name__ == "__main__":
    unittest.main()
