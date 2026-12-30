"""Replay a sealed single-writer export using the original first-payment metrics."""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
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
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")


def _rows(source, width, label):
    # In particular, dict iteration yields keys and tuple("V7") yields ("V", "7").
    if isinstance(source, (Mapping, str, bytes, bytearray, memoryview)):
        raise ValueError(f"invalid {label} collection")
    try:
        iterator = iter(source)
    except TypeError as exc:
        raise ValueError(f"invalid {label} collection") from exc
    for row in iterator:
        if not isinstance(row, (list, tuple)) or len(row) != width:
            raise ValueError(f"invalid {label} row")
        yield tuple(row)


def _key(value):
    # Check for blank input without normalizing, casting or removing leading zeros.
    return isinstance(value, str) and bool(value.strip())


def _voids(source):
    pairs = list(_rows(source, 2, "void"))
    if any(not _key(correction) or not _key(event) for correction, event in pairs):
        raise ValueError("invalid void correction or event ID")
    return pairs


@dataclass(frozen=True)
class VoidManifest:
    """Independent approval for one batch of permanent invalidations in this stream."""

    batch_no: int
    pairs: tuple[tuple[str, str], ...]

    def __post_init__(self):
        require_batch(self.batch_no)
        rows = _voids(self.pairs)
        if len({v for v, _ in rows}) != len(rows) or len({e for _, e in rows}) != len(rows):
            raise ValueError("duplicate correction or event in void manifest")
        object.__setattr__(self, "pairs", tuple(sorted(rows)))

    def _check_pairs(self, number, rows):
        if self.batch_no != number or self.pairs != tuple(sorted(rows)):
            raise ValueError("void manifest mismatch")

    def audit(self, db):
        """Read the batch header and stored pairs together. Empty differs from missing."""
        rows = db.execute("""
            SELECT v.correction_id, v.event_id
            FROM sealed_batch b LEFT JOIN fact_void v USING (batch_no)
            WHERE b.batch_no = ?
        """, [self.batch_no]).fetchall()
        if not rows:
            raise ValueError("unknown batch")
        self._check_pairs(self.batch_no, [] if rows == [(None, None)] else rows)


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


def check_owner_changes(db, number):
    # Compare with the immediately preceding seal, not with the original
    # account or the latest person. Reject a void in this same transaction.
    invalid = db.execute("""
        SELECT 1
        FROM payment_owner_change c
        LEFT JOIN payment_owners_at(?) p ON p.event_id = c.event_id
        LEFT JOIN identities_at(?) a ON a.member_id = c.new_member
        LEFT JOIN fact_void v ON v.event_id = c.event_id AND v.batch_no = c.batch_no
        WHERE c.batch_no = ? AND (
            p.event_id IS NULL OR p.member_id <> c.expected_member
            OR p.owner_revision <> c.expected_revision
            OR a.member_id IS NULL OR v.event_id IS NOT NULL
        )
        LIMIT 1
    """, [number - 1, number, number]).fetchone()
    if invalid:
        raise ValueError("invalid or stale payment owner change")


def _owner_rows(owner_changes, number):
    changes = list(_rows(owner_changes, 4, "payment owner change"))
    for event, previous, revision, target in changes:
        if (not all(_key(key) for key in (event, previous, target)) or previous == target
                or type(revision) is not int or not 0 <= revision < number):
            raise ValueError("invalid payment owner change")
    return changes


@dataclass(frozen=True)
class OwnerManifest:
    """Independently approved payment transfers for one batch."""

    batch_no: int
    changes: tuple[tuple[str, str, int, str], ...]

    def __post_init__(self):
        require_batch(self.batch_no)
        rows = _owner_rows(self.changes, self.batch_no)
        if len({row[0] for row in rows}) != len(rows):
            raise ValueError("duplicate payment in owner manifest")
        object.__setattr__(self, "changes", tuple(sorted(rows)))

    def check(self, number, rows):
        if number != self.batch_no or tuple(sorted(rows)) != self.changes:
            raise ValueError("owner manifest mismatch")

    def audit(self, db):
        rows = db.execute("""
            SELECT c.event_id, c.expected_member, c.expected_revision, c.new_member
            FROM sealed_batch b LEFT JOIN payment_owner_change c USING (batch_no)
            WHERE b.batch_no = ?
        """, [self.batch_no]).fetchall()
        if not rows:
            raise ValueError("unknown batch")
        self.check(self.batch_no, [] if rows == [(None,) * 4] else rows)


def load_batch(db, number, available_at, payments, voids, *, signups=(), identities=(),
               void_manifest=None, owner_changes=(), owner_manifest=None):
    """Import an ordered batch on an idle writer. Without a corresponding manifest, trust upstream selection."""
    require_batch(number)
    require_instant(available_at)
    # Comparisons sharing one tzinfo object ignore fold during a clock rollback.
    available_at = available_at.astimezone(timezone.utc)
    payments = list(_rows(payments, 4, "payment"))
    voids = _voids(voids)
    if void_manifest is not None:
        if not isinstance(void_manifest, VoidManifest):
            raise ValueError("invalid void manifest")
        void_manifest._check_pairs(number, voids)
    signups = list(_rows(signups, 2, "signup"))
    assignments = list(_rows(identities, 2, "identity"))
    if any(not _key(member) or not _key(person) for member, person in assignments):
        raise ValueError("invalid identity assignment")
    changes = _owner_rows(owner_changes, number)
    if owner_manifest is not None:
        if not isinstance(owner_manifest, OwnerManifest):
            raise ValueError("invalid owner manifest")
        owner_manifest.check(number, changes)
    available_day = available_at.astimezone(timezone(timedelta(hours=8))).date()
    for member, day in signups:
        if not _key(member) or type(day) is not date or day > available_day:
            raise ValueError("invalid signup correction")
    for event, member, product, paid_at in payments:
        if not _key(event) or not isinstance(product, str):
            raise ValueError("invalid payment event or product")
        if not _key(member):
            raise ValueError("invalid payment member")
        require_instant(paid_at)
        if paid_at.astimezone(timezone.utc) > available_at:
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
            old_changes = db.execute(
                "SELECT event_id, expected_member, expected_revision, new_member "
                "FROM payment_owner_change WHERE batch_no = ?", [number],
            ).fetchall()
            # Read plain UTC timestamps, avoiding Python timezone-provider dependencies.
            expected = [(event, member, product, paid.astimezone(timezone.utc).replace(tzinfo=None))
                        for event, member, product, paid in payments]
            if (not existing[0] or sorted(old_payments) != sorted(expected)
                    or sorted(old_voids) != sorted(voids)
                    or sorted(old_signups) != sorted(signups)
                    or sorted(old_identities) != sorted(assignments)
                    or sorted(old_changes) != sorted(changes)):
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
            for row in changes:
                db.execute("INSERT INTO payment_owner_change VALUES (?, ?, ?, ?, ?)", [*row, number])
            if changes:
                check_owner_changes(db, number)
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


FIRST_PRODUCTS = Path(__file__).with_name("first_product.sql").read_text(encoding="utf-8")


def _check_report_range(db, number, start, end):
    require_batch(number)
    if start >= end:
        raise ValueError("empty date range")
    if not db.execute("SELECT 1 FROM sealed_batch WHERE batch_no = ?", [number]).fetchone():
        raise ValueError("unknown batch")


def report(db, number, start, end):
    """Use Beijing dates [start, end). Never fall back to the latest batch."""
    _check_report_range(db, number, start, end)
    return db.execute(DAILY, [number, number, start, end, start, end]).fetchall()


def first_products(db, number, start, end):
    """Partition first_overall by product, keeping cross-product ties pending."""
    _check_report_range(db, number, start, end)
    return db.execute(FIRST_PRODUCTS, [number, number, start, end]).fetchall()


def first_changes(db, before, after, start, end):
    """Return both sides of each changed person if either first day is in range."""
    for number in (before, after):
        _check_report_range(db, number, start, end)
    sql = Path(__file__).with_name("first_changes.sql").read_text(encoding="utf-8")
    return db.execute(sql, [before, after, start, end]).fetchall()
