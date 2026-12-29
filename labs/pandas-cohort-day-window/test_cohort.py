from datetime import date
from decimal import Decimal
import unittest

import pandas as pd

from audit import Row, audit, compare
from cohort import cohort_totals, cumulative_ltv, display_ltv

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
        self.assertEqual(cumulative_ltv(members, cents), [Decimal(9) / 7, Decimal(207) / 7])
        self.assertEqual([display_ltv(9, members), display_ltv(sum(cents), members)],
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

    def test_half_up_once_after_summing_and_no_ambient_rounding(self):
        from decimal import localcontext, ROUND_DOWN
        with localcontext() as ctx:
            ctx.rounding = ROUND_DOWN
            ctx.prec = 3
            self.assertEqual(display_ltv(29, 8), Decimal("3.63"))
            self.assertEqual(display_ltv(227, 8), Decimal("28.38"))
            self.assertEqual(display_ltv(1, 201), Decimal("0.00"))
            self.assertEqual(display_ltv(1, 200), Decimal("0.01"))
            self.assertEqual(display_ltv(0, 7), Decimal("0.00"))
        for inputs in [(0, 0), (-1, 7), (1.0, 8), (True, 8)]:
            with self.assertRaises(ValueError):
                display_ltv(*inputs)

    def test_mixed_offset_and_naive_time_must_not_shift_d0(self):
        p = PAYMENTS.iloc[1:3].copy()
        p["paid_utc"] = ["2026-12-01T23:59:59+08:00", "2026-12-01T16:00:00Z"]
        self.assertEqual(cohort_totals(SIGNUPS, p, DAY, END, 1), (7, [4, 4]))
        p.loc[p.index[0], "paid_utc"] = "2026-12-01T23:59:59"
        with self.assertRaisesRegex(ValueError, "explicit UTC offset"):
            cohort_totals(SIGNUPS, p, DAY, END, 1)
        with self.assertRaisesRegex(ValueError, "explicit UTC offset"):
            cohort_totals(SIGNUPS.assign(signup_utc="2026-12-01"), PAYMENTS, DAY, END, 1)

    def test_stream_scoped_events_and_signed_overflow(self):
        p = PAYMENTS.iloc[1:3].assign(stream=["mall", "draw"], event_id=[2, 2])
        self.assertEqual(cohort_totals(SIGNUPS, p, DAY, END, 1), (7, [8, 0]))
        with self.assertRaisesRegex(ValueError, "payment event IDs"):
            cohort_totals(SIGNUPS, p.assign(stream="mall"), DAY, END, 1)
        with self.assertRaisesRegex(ValueError, "payment member"):
            cohort_totals(SIGNUPS, p.assign(member_id=None), DAY, END, 1)
        big = p.assign(cents=[2**63 - 1, 1])
        self.assertEqual(cohort_totals(SIGNUPS, big, DAY, END, 1), (7, [2**63, 0]))

    def test_equal_display_does_not_certify_the_amount(self):
        key = ("TOTAL", None, 0)
        one = Row(201, 201, 1, 1, display_ltv(1, 201))
        zero = Row(201, 201, 0, 0, display_ltv(0, 201))
        self.assertEqual(zero.per_registration, one.per_registration)
        with self.assertRaisesRegex(ValueError, "first"):
            compare({key: one}, {key: zero})
        with self.assertRaisesRegex(ValueError, "keys"):
            compare({key: zero}, {})

    def test_missing_stream_or_current_day_is_pending_even_without_sales(self):
        opts = dict(first=DAY, end=END, today=END, horizon=0, fixed=True)
        p = PAYMENTS.iloc[:0].assign(stream="mall")
        closed = [(DAY, "mall"), (DAY, "draw")]
        key = ("TOTAL", None, 0)
        self.assertEqual(audit(SIGNUPS, p, closed, **opts)[key], Row(7, 7, 0, 0, Decimal("0.00")))
        self.assertEqual(audit(SIGNUPS, p, closed[:1], **opts)[key], Row(7, 0, None, None, None))
        with self.assertRaisesRegex(ValueError, "coverage"):
            audit(SIGNUPS, p, closed[:1] * 2, **opts)
        opts["today"] = DAY
        self.assertEqual(audit(SIGNUPS, p, closed, **opts)[key], Row(7, 0, None, None, None))
        duplicate = pd.concat([PAYMENTS.iloc[:1]] * 2).assign(stream="mall")
        with self.assertRaisesRegex(ValueError, "payment event IDs"):
            audit(SIGNUPS, duplicate, [], **opts)

    def test_same_day_different_spenders_are_distinct_from_registration_count(self):
        self.assertEqual(PAYMENTS.loc[1:3, "member_id"].nunique(), 3)
        self.assertEqual(cohort_totals(SIGNUPS, PAYMENTS, DAY, END, 0), (7, [9]))


class CaptureTest(unittest.TestCase):
    def test_shared_capture_identity(self):
        from audit import audit_captures
        from verify_captures import CLOSED, OPTIONS, PAYMENTS, SIGNUPS, TOTAL

        def run(rows, closed=CLOSED):
            return audit_captures(SIGNUPS, rows, closed, **OPTIONS)[TOTAL]

        for rows in (PAYMENTS, PAYMENTS.assign(cents=[900, 901]),
                     PAYMENTS.assign(member_id=["A", "outside"]),
                     PAYMENTS.assign(stream="mall")):
            with self.assertRaisesRegex(ValueError, "repeated capture"):
                run(rows)
        for bad in (None, "", "001 ", 1):
            with self.assertRaisesRegex(ValueError, "invalid capture identity"):
                run(PAYMENTS.assign(capture_id=["001", bad]))
        with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
            run(PAYMENTS.drop(columns="provider"))
        for key, values in (("provider", ["p", "q"]), ("merchant", ["store", "other"]),
                            ("capture_id", ["001", "1"])):
            rows = PAYMENTS.assign(event_id="same", **{key: values})
            self.assertEqual(run(rows).first, 1800)
            self.assertIsNone(run(rows, CLOSED[:1]).first)
