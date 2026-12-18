"""Replay a sealed single-writer export using the original first-payment metrics."""
from datetime import date, timedelta, timezone
from pathlib import Path


# Only the trusted, adjacent SQL file is interpolated. All data is bound separately.
METRICS = Path(__file__).with_name("report.sql").read_text(encoding="utf-8").strip().removesuffix(";")
DAILY = f"""
WITH accounts AS (SELECT * FROM identities_at(?)),
pay_event AS (
    SELECT p.event_id, a.person_id AS member_id, p.product, p.paid_at, p.status
    FROM valid_payments_at(?) p JOIN accounts a USING (member_id)
),
members AS (
    SELECT person_id AS member_id, min(signup_day) AS signup_day
    FROM accounts GROUP BY person_id
    HAVING count(*) = count(signup_day)
),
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


def check_identities(db, number):
    # The new rows may redirect a previous root. Validate the resulting full map.
    invalid = db.execute("""
        WITH accounts AS (SELECT * FROM identities_at(?))
        SELECT 1 FROM identity_change link
        ANTI JOIN accounts USING (member_id)
        WHERE link.batch_no = ?
        UNION ALL
        SELECT 1 FROM accounts a
        LEFT JOIN accounts target ON a.person_id = target.member_id
        WHERE target.member_id IS NULL OR target.person_id <> target.member_id
        LIMIT 1
    """, [number, number]).fetchone()
    if invalid:
        raise ValueError("unknown account or indirect identity")


def load_batch(db, number, available_at, payments, voids, *, signups=(), identities=()):
    """Import one complete, ordered batch on a dedicated, idle writer connection."""
    require_batch(number)
    require_instant(available_at)
    payments, voids = list(map(tuple, payments)), list(map(tuple, voids))
    signups = list(map(tuple, signups))
    # tuple("AB") is ("A", "B"): do not silently turn a string into a merge.
    assignments = []
    for row in identities:
        if (not isinstance(row, (list, tuple)) or len(row) != 2
                or not all(isinstance(key, str) and key.strip() for key in row)):
            raise ValueError("invalid identity assignment")
        assignments.append(tuple(row))
    available_day = available_at.astimezone(timezone(timedelta(hours=8))).date()
    for member, day in signups:
        if (not isinstance(member, str) or not member.strip()
                or type(day) is not date or day > available_day):
            raise ValueError("invalid signup correction")
    for _, member, _, paid_at in payments:
        if not isinstance(member, str) or not member.strip():
            raise ValueError("invalid payment member")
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
            old_signups = db.execute(
                "SELECT member_id, signup_day FROM signup_change WHERE batch_no = ?", [number]
            ).fetchall()
            old_identities = db.execute(
                "SELECT member_id, person_id FROM identity_change WHERE batch_no = ?", [number]
            ).fetchall()
            # Read plain UTC timestamps, avoiding Python timezone-provider dependencies.
            expected = [(event, member, product, paid.astimezone(timezone.utc).replace(tzinfo=None))
                        for event, member, product, paid in payments]
            if (not existing[0] or sorted(old_payments) != sorted(expected)
                    or sorted(old_voids) != sorted(voids)
                    or sorted(old_signups) != sorted(signups)
                    or sorted(old_identities) != sorted(assignments)):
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
            for member, day in signups:
                db.execute("INSERT INTO signup_change VALUES (?, ?, ?)", [member, day, number])
            for member, person in assignments:
                db.execute("INSERT INTO identity_change VALUES (?, ?, ?)", [member, person, number])
            if assignments:
                check_identities(db, number)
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
    return db.execute(DAILY, [number, number, start, end, start, end]).fetchall()
