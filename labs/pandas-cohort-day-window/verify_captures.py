"""Compare the disjoint-stream assumption with a shared capture identity."""
from datetime import date
from decimal import Decimal

import pandas as pd

from audit import Row, audit, audit_captures

DAY = date(2026, 12, 1)
END = date(2026, 12, 2)
OPTIONS = dict(first=DAY, end=END, today=END, horizon=0, fixed=True)
CLOSED = [(DAY, "mall"), (DAY, "draw")]
TOTAL = ("TOTAL", None, 0)
SIGNUPS = pd.DataFrame({"member_id": ["A", "B"], "signup_utc": ["2026-12-01T00:00:00Z"] * 2})
PAYMENTS = pd.DataFrame([
    ("mall", "m1", "A", "2026-12-01T00:01:00Z", 900, "p", "store", "001"),
    ("draw", "d9", "A", "2026-12-01T00:01:00Z", 900, "p", "store", "001"),
], columns=["stream", "event_id", "member_id", "paid_utc", "cents",
            "provider", "merchant", "capture_id"])


def main():
    unchecked = audit(SIGNUPS, PAYMENTS, CLOSED, **OPTIONS)[TOTAL]
    assert unchecked == Row(2, 2, 1800, 1800, Decimal("900.00"))
    print("unchecked D0=1800 LTV0=900.00")
    try:
        audit_captures(SIGNUPS, PAYMENTS, CLOSED, **OPTIONS)
    except ValueError as error:
        assert str(error) == "repeated capture at records [1, 2]"
        print(error)
    else:
        raise AssertionError("double counted capture")
    # A replacement export after independent review attributes the payment to mall.
    corrected = PAYMENTS[PAYMENTS.stream == "mall"]
    for _ in range(2):
        row = audit_captures(SIGNUPS, corrected, CLOSED, **OPTIONS)[TOTAL]
        assert row == Row(2, 2, 900, 900, Decimal("450.00"))
    print("corrected twice D0=900 registered=2 LTV0=450.00")


if __name__ == "__main__":
    main()
