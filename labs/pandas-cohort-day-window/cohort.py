from datetime import date, timedelta
from decimal import Decimal
from numbers import Integral

import pandas as pd


def shanghai_days(utc):
    return utc.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None).dt.normalize()


def explicit_utc(values):
    # utc=True alone assumes a timezone for a naive value. Check the source first.
    if values.isna().any() or any(pd.Timestamp(value).tzinfo is None for value in values):
        raise ValueError("expected an explicit UTC offset on every timestamp")
    return pd.to_datetime(values, utc=True, format="ISO8601", errors="raise")


def display_ltv(total_cents, registered):
    """Nonnegative gross cents per registration, rounded once to 0.01 cent, ties up."""
    if any(isinstance(n, bool) or not isinstance(n, Integral) for n in (total_cents, registered)):
        raise ValueError("integer amounts and counts required")
    if total_cents < 0 or registered <= 0:
        raise ValueError("invalid gross total or denominator")
    hundredths, remainder = divmod(int(total_cents) * 100, int(registered))
    if 2 * remainder >= int(registered):
        hundredths += 1
    whole, fraction = divmod(hundredths, 100)
    return Decimal(f"{whole}.{fraction:02d}")


def prepare(signups, payments):
    if signups.member_id.isna().any() or not signups.member_id.is_unique:
        raise ValueError("signup member IDs must be non-null and unique")
    keys = ["stream", "event_id"] if "stream" in payments.columns else ["event_id"]
    if payments[keys].isna().any().any() or payments.duplicated(keys).any():
        raise ValueError("payment event IDs must be non-null and unique within a stream")
    if payments.member_id.isna().any():
        raise ValueError("payment member IDs must be non-null")
    if (not pd.api.types.is_integer_dtype(payments.cents) or
            payments.cents.isna().any() or (payments.cents < 0).any()):
        raise ValueError("payment cents must be non-negative integers")

    members = signups.assign(signup_utc=explicit_utc(signups.signup_utc))
    facts = payments.assign(paid_utc=explicit_utc(payments.paid_utc))
    return members, facts


def cohort_totals(signups, payments, cohort_day: date, last_complete_day: date, horizon: int):
    if type(horizon) is not int or horizon < 0:
        raise ValueError("horizon must be non-negative")
    if cohort_day + timedelta(days=horizon) > last_complete_day:
        raise ValueError("observation window is incomplete")
    members, facts = prepare(signups, payments)
    return daily_totals(members, facts, cohort_day, horizon)


def daily_totals(members, facts, cohort_day, horizon):
    """Compute gross totals after the caller has established the complete prefix."""
    cohort = members.loc[shanghai_days(members.signup_utc).dt.date == cohort_day]
    if cohort.empty:
        raise ValueError("no signups in selected cohort")

    matched = facts.merge(cohort[["member_id", "signup_utc"]], on="member_id",
                          how="inner", validate="many_to_one")
    matched = matched.loc[matched.paid_utc >= matched.signup_utc].copy()
    matched["day_index"] = (shanghai_days(matched.paid_utc) - pd.Timestamp(cohort_day)).dt.days
    eligible = matched.loc[matched.day_index.between(0, horizon)]
    # Convert each amount before adding. Casting a wrapped int64 total is too late.
    total = [0] * (horizon + 1)
    for idx, amounts in eligible.groupby("day_index")["cents"]:
        total[int(idx)] = sum(map(int, amounts))
    return len(cohort), total


def cumulative_ltv(signups, daily_cents):
    if isinstance(signups, bool) or not isinstance(signups, Integral) or signups <= 0:
        raise ValueError("invalid denominator")
    signups = int(signups)
    running = 0
    output = []
    for cents in daily_cents:
        if isinstance(cents, bool) or not isinstance(cents, Integral) or cents < 0:
            raise ValueError("daily gross must be a non-negative integer")
        running += int(cents)
        output.append(Decimal(running) / Decimal(signups))
    return output
