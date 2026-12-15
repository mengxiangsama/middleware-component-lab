"""Replay a sealed single-writer export using the original first-payment metrics."""
from datetime import timezone
from pathlib import Path


# Only the trusted, adjacent SQL file is interpolated. All data is bound separately.
METRICS = Path(__file__).with_name("report.sql").read_text(encoding="utf-8").strip().removesuffix(";")
DAILY = f"""
WITH pay_event AS (SELECT * FROM valid_payments_at(?)),
daily AS ({METRICS}),
calendar AS (
    SELECT d::DATE AS paid_day
    FROM range(?::DATE, ?::DATE, INTERVAL 1 DAY) AS dates(d)
)
SELECT c.paid_day,
       coalesce(d.paying_members, 0) AS paying_members,
       coalesce(d.first_overall, 0) AS first_overall,
       coalesce(d.first_draw, 0) AS first_draw,
       coalesce(d.first_mall, 0) AS first_mall,
       coalesce(d.signup_day_payers, 0) AS signup_day_payers
FROM calendar c LEFT JOIN daily d USING (paid_day)
ORDER BY c.paid_day
"""


def require_batch(number):
    if type(number) is not int or not 0 < number < 2**63:
        raise ValueError("invalid batch number")


def require_instant(value):
    if value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")


def load_batch(db, number, available_at, payments, voids):
    """Import one complete, ordered batch on a dedicated, idle writer connection."""
    require_batch(number)
    require_instant(available_at)
    payments, voids = list(map(tuple, payments)), list(map(tuple, voids))
    for _, _, _, paid_at in payments:
        require_instant(paid_at)
        if paid_at > available_at:
            raise ValueError("payment later than its batch")
    db.begin()
    try:
        existing = db.execute(
            "SELECT available_at = ? FROM sealed_batch WHERE batch_no = ?", [available_at, number]
        ).fetchone()
        if existing:
            old_payments = db.execute(
                "SELECT event_id, member_id, product, timezone('UTC', paid_at) "
                "FROM payment_fact WHERE batch_no = ?",
                [number],
            ).fetchall()
            old_voids = db.execute(
                "SELECT correction_id, event_id FROM fact_void WHERE batch_no = ?", [number]
            ).fetchall()
            # Read plain UTC timestamps, avoiding Python timezone-provider dependencies.
            expected = [(event, member, product, paid.astimezone(timezone.utc).replace(tzinfo=None))
                        for event, member, product, paid in payments]
            if (not existing[0] or sorted(old_payments) != sorted(expected)
                    or sorted(old_voids) != sorted(voids)):
                raise ValueError("batch payload conflict")
            result = "REPLAY"
        else:
            last, too_early = db.execute(
                "SELECT coalesce(max(batch_no), 0), max(available_at) >= ? FROM sealed_batch",
                [available_at],
            ).fetchone()
            if number != last + 1 or too_early:
                raise ValueError("gap or backdated batch")
            db.execute("INSERT INTO sealed_batch VALUES (?, ?)", [number, available_at])
            for row in payments:
                db.execute("INSERT INTO payment_fact VALUES (?, ?, ?, ?, ?)", [*row, number])
            for row in voids:
                db.execute("INSERT INTO fact_void VALUES (?, ?, ?)", [*row, number])
            result = "SEALED"
    except BaseException:
        db.rollback()
        raise
    db.commit()
    return result


def batch_before(db, cutoff):
    """Exclusive cutoff in the supplied manifest. Persist the returned number."""
    require_instant(cutoff)
    number, = db.execute(
        "SELECT max(batch_no) FROM sealed_batch WHERE available_at < ?", [cutoff]
    ).fetchone()
    if number is None:
        raise ValueError("no batch before cutoff")
    return number


def report(db, number, start, end):
    """Use Beijing dates [start, end). Never fall back to the latest batch."""
    require_batch(number)
    if start >= end:
        raise ValueError("empty date range")
    if not db.execute("SELECT 1 FROM sealed_batch WHERE batch_no = ?", [number]).fetchone():
        raise ValueError("unknown batch")
    return db.execute(DAILY, [number, start, end, start, end]).fetchall()
