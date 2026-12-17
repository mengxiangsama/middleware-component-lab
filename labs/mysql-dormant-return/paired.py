"""Read both paid-visitor cohorts from a single InnoDB snapshot."""
from __future__ import annotations

from contextlib import closing
from datetime import date
from pathlib import Path
from typing import NamedTuple


FIRST = Path(__file__).with_name("first-visit.sql").read_text(encoding="utf-8")
RETURNS = Path(__file__).with_name("returns.sql").read_text(encoding="utf-8")


class Pending(Exception):
    """The combined report must not publish even a zero yet."""


class Decision(NamedTuple):
    member_id: int
    previous_day: date | None
    first_state: str
    return_state: str


class Report(NamedTuple):
    day: date
    decisions: tuple[Decision, ...]

    @property
    def first_paid(self):
        return tuple(d.member_id for d in self.decisions if d.first_state == "DELAYED_FIRST_VISIT_PAID")

    @property
    def returned_paid(self):
        return tuple(d.member_id for d in self.decisions if d.return_state == "RETURNED_PAID")


def combine(day, first, returns):
    # returns.sql supplies coverage even if no one visited today.
    if not returns or any((visits, payments) != (1, 1) for _, _, visits, payments, _ in returns):
        raise Pending("daily coverage incomplete")
    if returns == ((None, None, 1, 1, None),) and not first:
        return Report(day, ())
    if not first or any(row[0] is None for row in returns):
        raise ValueError("invalid empty report")

    if len(first) != len(returns):
        raise ValueError("candidate counts differ")
    decisions = []
    for (member, initial), (other, previous, _, _, returning) in zip(first, returns):
        # Both queries must produce exactly one row per member in ascending order.
        if member != other or (decisions and member <= decisions[-1].member_id):
            raise ValueError("candidate identities differ or repeat")
        if initial in ("SIGNUP_UNKNOWN", "PENDING_SIGNUP_HISTORY", "PENDING_PAYMENTS"):
            raise Pending(initial)
        if previous is None:
            valid = returning == "NO_PROVEN_PREVIOUS_VISIT" and initial in (
                "TOO_SOON", "DELAYED_FIRST_VISIT_PAID", "DELAYED_FIRST_VISIT_NO_LATER_PAYMENT"
            )
        else:
            valid = initial == "OBSERVED_PRIOR_VISIT" and returning in (
                "RECENT", "RETURNED_PAID", "RETURNED_NO_LATER_PAYMENT"
            )
        if not valid:
            raise ValueError("incompatible first-visit and return decisions")
        decisions.append(Decision(member, previous, initial, returning))
    return Report(day, tuple(decisions))


def read_day(open_source, day):
    """open_source supplies a fresh, dedicated PyMySQL connection to the reporting schema."""
    if type(day) is not date:
        raise ValueError("expected a business date")
    with closing(open_source()) as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        try:
            cur.execute(FIRST, {"day": day})
            first = cur.fetchall()
            cur.execute(RETURNS, {"day": day})
            returns = cur.fetchall()
        finally:
            conn.rollback()  # End the read view before touching the local archive.
    return combine(day, first, returns)
