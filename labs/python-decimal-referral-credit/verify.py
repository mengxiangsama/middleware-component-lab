from decimal import (
    Context, Decimal, InvalidOperation, Overflow, ROUND_DOWN, localcontext,
)
import re
import sys
import unittest

CENT = Decimal("0.01")
RATE = Decimal("0.01")
AMOUNT = re.compile(r"(?:0|[1-9][0-9]{0,9})\.[0-9]{2}")


def earned_credit(paid_text):
    if not isinstance(paid_text, str) or not AMOUNT.fullmatch(paid_text):
        raise ValueError("expected nonnegative fixed-scale CNY text")
    # At most 12 coefficient digits and four fractional places before rounding.
    # Do not inherit traps or exponent bounds from a mutable DefaultContext.
    policy = Context(prec=26, rounding=ROUND_DOWN, Emin=-26, Emax=26,
                     clamp=0, flags=[], traps=[InvalidOperation, Overflow])
    with localcontext(policy):
        return (Decimal(paid_text) * RATE).quantize(CENT, rounding=ROUND_DOWN)


def booked_total(entries):
    """Sum already deduplicated, signed CNY postings without Decimal arithmetic."""
    cents = 0
    for entry in entries:
        if (not isinstance(entry, Decimal) or not entry.is_finite()
                or entry.as_tuple().exponent != -2):
            raise ValueError("expected a signed two-place Decimal posting")
        numerator, denominator = entry.as_integer_ratio()
        cents += numerator * 100 // denominator
    yuan, remainder = divmod(abs(cents), 100)
    sign = "-" if cents < 0 else ""
    return Decimal(f"{sign}{yuan}.{remainder:02d}")


class CreditTest(unittest.TestCase):
    def test_book_each_payment_not_monthly_aggregate(self):
        credits = [earned_credit("1.99"), earned_credit("1.99")]
        self.assertEqual(credits, [Decimal("0.01")] * 2)
        total = booked_total(credits)
        wrong = earned_credit("3.98")
        self.assertEqual((total, wrong), (Decimal("0.02"), Decimal("0.03")))
        print("two original bookings:", *credits, "; period ledger:", total, "; wrong post-aggregation:", wrong)

    def test_context_cannot_change_booked_cents(self):
        with localcontext() as outside:
            outside.prec = 2
            wrong = (Decimal("1.99") * RATE).quantize(CENT, rounding=ROUND_DOWN)
            self.assertEqual(wrong, Decimal("0.02"))
            self.assertEqual(earned_credit("1.99"), Decimal("0.01"))
            self.assertEqual(outside.prec, 2)
        print("outside precision 2 changes unrepaired calculation, not the booking")

    def test_scale_boundary_and_full_reversal_of_already_booked_credit(self):
        self.assertEqual(earned_credit("0.99"), Decimal("0.00"))
        self.assertEqual(earned_credit("1.00"), Decimal("0.01"))
        self.assertEqual(earned_credit("9999999999.99"), Decimal("99999999.99"))
        for invalid in ("1.999", "-1.99", "NaN", "1e2", " 1.99", 1.99):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                earned_credit(invalid)
        stored = {"P1": earned_credit("1.99"), "P2": earned_credit("1.99")}
        reversal = stored["P1"].copy_negate()
        self.assertEqual((reversal, booked_total([*stored.values(), reversal])),
                         (Decimal("-0.01"), Decimal("0.01")))
        print("example full-reversal rule:", reversal, "for P1; outstanding:", booked_total([*stored.values(), reversal]))


if __name__ == "__main__":
    print(sys.version.split()[0])
    unittest.main()
