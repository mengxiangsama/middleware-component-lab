from datetime import date, timedelta
from decimal import Decimal

import pandas as pd


def shanghai_days(utc):
    return utc.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None).dt.normalize()


def cohort_totals(signups, payments, cohort_day: date, last_complete_day: date, horizon: int):
    if horizon < 0:
        raise ValueError("horizon must be non-negative")
    if cohort_day + timedelta(days=horizon) > last_complete_day:
        raise ValueError("observation window is incomplete")
    if signups.member_id.isna().any() or not signups.member_id.is_unique:
        raise ValueError("signup member IDs must be non-null and unique")
    if not payments.event_id.is_unique or payments.event_id.isna().any():
        raise ValueError("payment event IDs must be non-null and unique")
    if (not pd.api.types.is_integer_dtype(payments.cents) or
            payments.cents.isna().any() or (payments.cents < 0).any()):
        raise ValueError("payment cents must be non-negative integers")

    members = signups.assign(
        signup_utc=pd.to_datetime(signups.signup_utc, utc=True, format="ISO8601", errors="raise")
    )
    facts = payments.assign(
        paid_utc=pd.to_datetime(payments.paid_utc, utc=True, format="ISO8601", errors="raise")
    )
    if members.signup_utc.isna().any() or facts.paid_utc.isna().any():
        raise ValueError("event timestamps cannot be null")
    cohort = members.loc[shanghai_days(members.signup_utc).dt.date == cohort_day]
    if cohort.empty:
        raise ValueError("no signups in selected cohort")

    matched = facts.merge(cohort[["member_id", "signup_utc"]], on="member_id",
                          how="inner", validate="many_to_one")
    matched = matched.loc[matched.paid_utc >= matched.signup_utc].copy()
    matched["day_index"] = (shanghai_days(matched.paid_utc) - pd.Timestamp(cohort_day)).dt.days
    eligible = matched.loc[matched.day_index.between(0, horizon)]
    daily = eligible.groupby("day_index").cents.sum().reindex(range(horizon + 1), fill_value=0)
    total = [int(x) for x in daily]
    return len(cohort), total


def cumulative_ltv(signups, daily_cents):
    running = 0
    output = []
    for cents in daily_cents:
        running += cents
        output.append(Decimal(running) / Decimal(signups))
    return output
