"""Append complete registration snapshots and reuse the exact-day visit query."""
from dataclasses import dataclass
from datetime import date
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from load import REPORT


@dataclass(frozen=True)
class SignupManifest:
    version: int
    start: date          # full coverage [start, end), including days with zero signups
    end: date
    rows: int
    digest: str
    sealed_on: date


def check_version(version):
    if type(version) is not int or not 0 < version < 2**31:
        raise ValueError("invalid signup version")


def load_signups(db, manifest, path, *, received_on):
    """The producer supplies a trusted full-file manifest. One idle writer connection."""
    m = manifest
    check_version(m.version)
    if (any(type(x) is not date for x in (m.start, m.end, m.sealed_on, received_on))
            or not m.start < m.end <= m.sealed_on <= received_on
            or type(m.rows) is not int or m.rows < 0):
        raise ValueError("invalid signup manifest")
    identity = (m.start, m.end, m.rows, m.digest, m.sealed_on)
    with TemporaryDirectory(prefix="signup-version-") as tmp:
        copy = Path(tmp) / "signups.parquet"
        shutil.copyfile(path, copy)
        with copy.open("rb") as inp:
            if hashlib.file_digest(inp, "sha256").hexdigest() != m.digest:
                raise ValueError("signup digest mismatch")
        db.execute("BEGIN")
        try:
            old = db.execute("""
                SELECT signup_from,signup_until,row_count,digest,sealed_on
                FROM signup_snapshot WHERE signup_version=?
            """, [m.version]).fetchone()
            if old is not None:
                if old != identity:
                    raise ValueError("conflicting signup snapshot")
                db.execute("COMMIT")
                return "REPLAY"
            db.execute("""CREATE TEMP TABLE signup_incoming AS
                          SELECT * FROM read_parquet(?, hive_partitioning=false)""", [str(copy)])
            columns = [r[:2] for r in db.execute("DESCRIBE signup_incoming").fetchall()]
            if columns != [("signup_version", "INTEGER"), ("member_id", "VARCHAR"),
                           ("signup_day", "DATE")]:
                raise ValueError("wrong signup columns")
            counts = db.execute("""
                SELECT count(*), count(DISTINCT member_id),
                       count(*) FILTER (WHERE signup_version IS DISTINCT FROM ?
                          OR signup_day IS NULL OR signup_day < ? OR signup_day >= ?
                          OR trim(member_id) = '')
                FROM signup_incoming
            """, [m.version, m.start, m.end]).fetchone()
            if counts != (m.rows, m.rows, 0):
                raise ValueError("invalid signup members or coverage")
            db.execute("INSERT INTO signup_snapshot VALUES (?,?,?,?,?,?,?)",
                       [m.version, *identity, received_on])
            db.execute("INSERT INTO signup_member BY NAME SELECT * FROM signup_incoming")
            db.execute("DROP TABLE signup_incoming")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")
        return "LOADED"


# Scope the existing query to this one full snapshot. Never update the fixed signup
# table or combine revisions member by member. Keep the outer order deterministic.
VERSIONED = """
    WITH signup AS (
        SELECT member_id, signup_day FROM signup_member WHERE signup_version=?
    )
    SELECT * FROM (
""" + REPORT.rstrip().removesuffix(";") + """
    ) AS matrix ORDER BY signup_day NULLS LAST
"""


def snapshot_rows(db, version, edition, start, end, today, n):
    """Internal to publish(): check coverage and read the matrix in its transaction."""
    coverage = db.execute("""
        SELECT signup_from, signup_until, received_on, row_count
        FROM signup_snapshot WHERE signup_version=?
    """, [version]).fetchone()
    if not coverage or coverage[2] > today:
        raise ValueError("signup snapshot unavailable")
    if not coverage[0] <= start < end <= coverage[1]:
        raise ValueError("signup window outside snapshot")
    actual = db.execute("SELECT count(*) FROM signup_member WHERE signup_version=?",
                        [version]).fetchone()[0]
    if actual != coverage[3]:
        raise ValueError("incomplete signup snapshot")
    return db.execute(VERSIONED, [version, edition, start, end, today, n]).fetchall()
