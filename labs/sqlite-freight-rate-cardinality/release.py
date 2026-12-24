"""Publish one account statement period/currency per file. Only this route may write it."""
import re

from freight import (Rejected, report, review_rows, validated_manifest, write_report,
                     write_transaction)

RELEASE_SCHEMA = """
CREATE TABLE freight_head (
    one INTEGER PRIMARY KEY CHECK (one = 1),
    period TEXT NOT NULL, currency TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0)
) STRICT;
"""


def approved_rows(manifest, rates):
    """Caller provides independently approved (account, service, cents) tuples."""
    prices = {}
    for row in rates:
        if not isinstance(row, (tuple, list)) or len(row) != 3:
            raise Rejected("approval", "invalid approved rate")
        account, service, cents = row
        if (any(not isinstance(v, str) or not v.strip() or v != v.strip() or "\0" in v
                for v in (account, service)) or type(cents) is not int
                or not 0 <= cents <= 2**63 - 1 or (account, service) in prices):
            raise Rejected("approval", "malformed or duplicate approved rate")
        prices[account, service] = cents
    keys = {(a, s) for a, _, s in manifest}
    if keys != prices.keys():
        raise Rejected("approval", "approved rate scope does not equal manifest tiers")
    return [(a, t, s, prices[a, s]) for a, t, s in manifest]


def publish_release(db, period, currency, revision, manifest, rates):
    if (not isinstance(period, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period)
            or not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency)
            or type(revision) is not int or not 0 < revision <= 2**63 - 1):
        raise Rejected("scope", "invalid period, currency, or revision")
    expected = validated_manifest(manifest)
    approved = approved_rows(expected, rates)
    with write_transaction(db):
        active = db.execute("SELECT period, currency, revision FROM main.freight_head").fetchone()
        if active is not None:
            if active[:2] != (period, currency):
                raise Rejected("scope", active[:2])
            if revision < active[2]:
                raise Rejected("stale_revision", active[2])
            if revision == active[2]:
                # A lost response may be replayed even if a new candidate is staged.
                if report(db) != approved:
                    raise Rejected("revision_conflict", revision)
                return "replayed"
        elif report(db):
            # The lab does not guess a version for legacy unversioned rows.
            raise Rejected("legacy", "reconcile and migrate unversioned report before switching writers")

        staged = review_rows(db, expected)
        if staged != approved:
            differences = [(a, t, s, got, want)
                           for (a, t, s, got), (_, _, _, want) in zip(staged, approved)
                           if got != want]
            raise Rejected("tariff_difference", differences)
        write_report(db, approved)
        db.execute("""INSERT INTO main.freight_head VALUES (1, ?, ?, ?)
                      ON CONFLICT(one) DO UPDATE SET revision = excluded.revision""",
                   (period, currency, revision))
        # Header triggers may skip the update or change already checked rows.
        if published_release(db) != ((period, currency, revision), approved):
            raise Rejected("publication_mismatch", revision)
        return "published"


def published_release(db):
    """One SELECT means one reader snapshot across the revision label and its rows."""
    rows = db.execute("""SELECT h.period, h.currency, h.revision,
                                p.account, p.tracking, p.service, p.cents
                         FROM main.freight_head h JOIN main.published p ON 1=1
                         ORDER BY p.account, p.tracking""").fetchall()
    if not rows:
        return None, []
    return rows[0][:3], [row[3:] for row in rows]
