"""Publish one nonempty, independently closed shipment batch at a fixed tariff version."""

from contextlib import contextmanager

# Preserve raw shipment duplicates for review. ANY in STRICT tables prevents
# numeric identifiers from being silently converted into plausible text keys.
SCHEMA = """
CREATE TABLE shipment (
    account ANY NOT NULL, tracking ANY NOT NULL, service ANY NOT NULL
) STRICT;
CREATE TABLE staged_rate (
    line_id INTEGER PRIMARY KEY,
    account ANY NOT NULL CHECK (typeof(account)='text'),
    service ANY NOT NULL CHECK (typeof(service)='text'),
    cents INTEGER NOT NULL CHECK (cents >= 0)
) STRICT;
CREATE TABLE published (
    account TEXT NOT NULL, tracking TEXT NOT NULL, service TEXT NOT NULL,
    cents INTEGER NOT NULL CHECK (cents >= 0),
    PRIMARY KEY (account, tracking)
) STRICT, WITHOUT ROWID;
"""

# EXCEPT compares sets. Check multiplicity separately, including two services for one key.
COVERAGE = """
WITH missing AS (
    SELECT account, tracking, service FROM temp.freight_manifest
    EXCEPT SELECT account, tracking, service FROM main.shipment
), unexpected AS (
    SELECT account, tracking, service FROM main.shipment
    EXCEPT SELECT account, tracking, service FROM temp.freight_manifest
)
SELECT 'missing', * FROM missing
UNION ALL SELECT 'unexpected', * FROM unexpected
UNION ALL SELECT 'duplicate', account, tracking, NULL FROM main.shipment
          GROUP BY account, tracking HAVING COUNT(*) > 1
ORDER BY 1, 2, 3, 4
"""

REVIEW = """
SELECT s.account, s.tracking, s.service, COUNT(r.line_id),
       CASE WHEN COUNT(r.line_id)=1 THEN MIN(r.cents) END
FROM main.shipment AS s LEFT JOIN main.staged_rate AS r
  ON r.account=s.account AND r.service=s.service
GROUP BY s.account, s.tracking, s.service ORDER BY s.account, s.tracking
"""


class Rejected(ValueError):
    """Business defects, distinct from lock contention or a failed database write."""

    def __init__(self, stage, details):
        self.stage = stage
        self.details = details
        super().__init__(stage, details)


def report(db):
    return db.execute(
        "SELECT account, tracking, service, cents FROM main.published ORDER BY account, tracking"
    ).fetchall()


def validated_manifest(manifest):
    expected = []
    seen = set()
    for pos, row in enumerate(manifest, 1):
        if (not isinstance(row, (list, tuple)) or len(row) != 3
                or any(not isinstance(x, str) or not x.strip() or x != x.strip() or "\0" in x
                       for x in row)):
            raise Rejected("manifest", ("invalid row", pos))
        account, tracking, service = row
        if (account, tracking) in seen:
            raise Rejected("manifest", ("duplicate", account, tracking))
        seen.add((account, tracking))
        expected.append((account, tracking, service))
    if not expected:
        raise Rejected("manifest", "empty")

    return sorted(expected)


@contextmanager
def write_transaction(db):
    # A failed BEGIN must not roll back the caller's transaction.
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def review_rows(db, expected):
    db.execute("""CREATE TEMP TABLE freight_manifest (
        account TEXT, tracking TEXT, service TEXT NOT NULL,
        PRIMARY KEY (account, tracking)
    ) STRICT, WITHOUT ROWID""")
    db.executemany("INSERT INTO temp.freight_manifest VALUES (?, ?, ?)", expected)
    mismatches = db.execute(COVERAGE).fetchall()
    if mismatches:
        raise Rejected("coverage", mismatches)

    rows = db.execute(REVIEW).fetchall()
    defects = [(a, t, n) for a, t, _, n, _ in rows if n != 1]
    if defects:
        raise Rejected("rates", defects)

    db.execute("DROP TABLE temp.freight_manifest")
    return [(a, t, service, cents) for a, t, service, _, cents in rows]


def write_report(db, priced):
    db.execute("DELETE FROM main.published")
    db.executemany("INSERT INTO main.published VALUES (?, ?, ?, ?)", priced)
    if report(db) != priced:
        raise RuntimeError("published rows differ from reviewed rows")


def replace_report(db, manifest):
    """Unversioned baseline. Do not mix this writer with a versioned publisher."""
    expected = validated_manifest(manifest)
    with write_transaction(db):
        write_report(db, review_rows(db, expected))
