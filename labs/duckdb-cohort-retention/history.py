"""Resolve an account at the visit instant, before member-level deduplication."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


HISTORY_SCHEMA = """
    CREATE TABLE account_span (
        edition INTEGER REFERENCES account_snapshot,
        origin VARCHAR CHECK (origin IN ('app','web','mini')),
        local_id VARCHAR CHECK (length(trim(local_id)) > 0),
        member_id VARCHAR NOT NULL CHECK (length(trim(member_id)) > 0),
        start_us BIGINT, end_us BIGINT NOT NULL CHECK (end_us > start_us),
        PRIMARY KEY (edition, origin, local_id, start_us)
    );
    ALTER TABLE visits ADD COLUMN local_id VARCHAR;
    ALTER TABLE visits ADD COLUMN occurred_us BIGINT;
    ALTER TABLE visits ADD COLUMN start_us BIGINT
"""


def validate_spans(rows):
    """Small authoritative snapshot. Allow gaps and adjacent transfers, never overlaps."""
    previous = {}
    for origin, local, _, start, end in sorted(rows, key=lambda row: row[3]):
        if (origin, local) in previous and previous[origin, local] > start:
            raise ValueError("overlapping account spans")
        previous[origin, local] = end


def day_bounds(day):
    # Use two local midnights. Avoid floating-point epoch conversions and
    # implicit casts through the DuckDB session time zone.
    zone = ZoneInfo("Asia/Shanghai")
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)

    def start(d):
        instant = datetime.combine(d, time.min, tzinfo=zone)
        return (instant - epoch) // timedelta(microseconds=1)

    return start(day), start(day + timedelta(days=1))


def insert_at_visit(db, day):
    """Called inside load_batch's transaction, after the partition check."""
    if db.execute("""
        SELECT 1 FROM incoming
        WHERE occurred_us IS NULL OR occurred_us < ? OR occurred_us >= ? LIMIT 1
    """, day_bounds(day)).fetchone():
        raise ValueError("visit outside business day")

    # One temporary identity per input row, even for byte-for-byte duplicates.
    # Checking only the total could hide a missing row and a double match.
    db.execute("""
        CREATE TEMP TABLE resolved_visits AS
        SELECT v.*, s.member_id, s.start_us
        FROM (SELECT row_number() OVER () AS visit_no, * FROM incoming) v
        LEFT JOIN account_span s
          ON v.edition = s.edition AND v.origin = s.origin AND v.local_id = s.local_id
         AND v.occurred_us >= s.start_us AND v.occurred_us < s.end_us
    """)
    if db.execute("""
        SELECT 1 FROM resolved_visits GROUP BY visit_no
        HAVING count(member_id) <> 1 LIMIT 1
    """).fetchone():
        raise ValueError("visit needs exactly one owner")
    db.execute("""
        INSERT INTO visits BY NAME
        SELECT * EXCLUDE (visit_no) FROM resolved_visits
    """)
    db.execute("DROP TABLE resolved_visits")
