from datetime import date
from decimal import Decimal
import unittest

import pandas as pd

from cohort import cohort_totals, cumulative_ltv

DAY = date(2026, 12, 1)
END = date(2026, 12, 2)
START = "2026-11-30T16:00:00Z"
SIGNUPS = pd.DataFrame({"member_id": list("ABCDEFG"), "signup_utc": [START] * 7})
PAYMENTS = pd.DataFrame([
    ("a-before", "A", "2026-11-30T15:59:59Z", 1000),
    ("a0", "A", START, 4),
    ("b0", "B", "2026-11-30T16:00:10Z", 4),
    ("c0", "C", "2026-12-01T15:59:59Z", 1),
    ("a1", "A", "2026-12-01T16:00:00Z", 198),
    ("a2", "A", "2026-12-02T16:00:00Z", 500),
    ("z0", "Z", START, 999),
], columns=["event_id", "member_id", "paid_utc", "cents"])


class CohortWindowTest(unittest.TestCase):
    def test_day0_separate_from_cumulative_and_fixed_denominator(self):
        members, cents = cohort_totals(SIGNUPS, PAYMENTS, DAY, END, 1)
        self.assertEqual((members, cents), (7, [9, 198]))
        self.assertEqual([x.quantize(Decimal(".01")) for x in cumulative_ltv(members, cents)],
                         [Decimal("1.29"), Decimal("29.57")])

    def test_complete_but_empty_day_versus_not_observed(self):
        self.assertEqual(cohort_totals(SIGNUPS, PAYMENTS.iloc[:4], DAY, END, 1), (7, [9, 0]))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            cohort_totals(SIGNUPS, PAYMENTS, DAY, DAY, 1)

    def test_duplicate_signup_or_event_rejects_instead_of_overcounting(self):
        with self.assertRaisesRegex(ValueError, "signup member IDs"):
            cohort_totals(pd.concat([SIGNUPS, SIGNUPS.iloc[:1]]), PAYMENTS, DAY, END, 1)
        with self.assertRaisesRegex(ValueError, "payment event IDs"):
            cohort_totals(SIGNUPS, pd.concat([PAYMENTS, PAYMENTS.iloc[:1]]), DAY, END, 1)
