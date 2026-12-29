"""Small gross LTV audit for the disjoint mall and draw streams in ltv.sql."""
from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple, Optional

from cohort import daily_totals, display_ltv, prepare, shanghai_days


class Row(NamedTuple):
    registered: int
    observed: int
    first: Optional[int]
    cumulative: Optional[int]
    per_registration: Optional[Decimal]


CAPTURE_KEY = ["provider", "merchant", "capture_id"]


def audit_captures(signups, payments, closed, **window):
    """One complete successful capture per row. Reject overlap before cohort filtering."""
    if not payments.columns.is_unique or not set(CAPTURE_KEY).issubset(payments.columns):
        raise ValueError("missing or ambiguous capture columns")
    for name in CAPTURE_KEY:
        if not all(isinstance(v, str) and v and v == v.strip() for v in payments[name]):
            raise ValueError(f"invalid capture identity: {name}")
    repeated = payments.duplicated(subset=CAPTURE_KEY, keep=False)
    if repeated.any():
        positions = [i for i, flag in enumerate(repeated, 1) if flag]
        raise ValueError(f"repeated capture at records {positions}")
    return audit(signups, payments, closed, **window)


def audit(signups, payments, closed, *, first, end, today, horizon, fixed):
    """Key rows by (scope, cohort date or None, day number), just like the SQL result."""
    if type(horizon) is not int or horizon < 0 or first >= end or type(fixed) is not bool:
        raise ValueError("invalid report window")
    streams = {"mall", "draw"}
    if not set(payments.stream).issubset(streams):
        raise ValueError("unexpected payment stream")
    coverage = set(closed)
    if len(coverage) != len(closed) or any(stream not in streams for _, stream in coverage):
        raise ValueError("invalid coverage")
    members, facts = prepare(signups, payments)
    days = shanghai_days(members.signup_utc).dt.date
    selected = sorted(set(days[(days >= first) & (days < end)]))
    if not selected:
        return {}

    rows = {}
    for day in selected:
        count = int((days == day).sum())
        # Even if a later day has closed, an earlier gap still blocks all later cumulative cells.
        ready = -1
        for index in range(horizon + 1):
            business_day = day + timedelta(days=index)
            if business_day >= today or any((business_day, s) not in coverage for s in streams):
                break
            ready = index
        daily = []
        if ready >= 0:
            _, daily = daily_totals(members, facts, day, ready)
        total = 0
        for index in range(horizon + 1):
            key = ("COHORT", day, index)
            if index > ready:
                rows[key] = Row(count, 0, None, None, None)
            else:
                total += daily[index]
                rows[key] = Row(count, count, total if index == 0 else None, total,
                                display_ltv(total, count))

    for index in range(horizon + 1):
        registered = observed = amount = 0
        for day in selected:
            detail = rows["COHORT", day, index]
            registered += detail.registered
            if rows["COHORT", day, horizon if fixed else index].observed:
                observed += detail.observed
                amount += detail.cumulative
        rows["TOTAL", None, index] = Row(
            registered, observed, amount if observed and index == 0 else None,
            amount if observed else None, display_ltv(amount, observed) if observed else None)
    return rows


def compare(sql, offline):
    """Compare exact inputs to the displayed ratio first. Do not accept matching rounded values alone."""
    if sql.keys() != offline.keys():
        raise ValueError("different report keys")
    for key, expected in sql.items():
        for field in Row._fields:
            if getattr(expected, field) != getattr(offline[key], field):
                raise ValueError(f"mismatch at {key}: {field}")
