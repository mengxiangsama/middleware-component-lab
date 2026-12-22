"""Load one sealed export into a local DuckDB file and query exact-day retention."""
import hashlib
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from accounts import account_table, insert_mapped, mapping_for
from history import insert_at_visit

HERE = Path(__file__).parent
REPORT = (HERE / "report.sql").read_text(encoding="utf-8")
COLUMNS = [("edition", "INTEGER"), ("visit_day", "DATE"),
           ("origin", "VARCHAR"), ("member_id", "VARCHAR")]


@dataclass(frozen=True)
class Manifest:
    edition: int
    visit_day: date
    origin: str
    row_count: int
    digest: str
    sealed_on: date


def initialize_calendar(db, spans):
    """Create a fresh database with one immutable calendar. Never edit a live edition."""
    rows = list(spans)
    if not rows:
        raise ValueError("empty source calendar")
    for origin, start, end in rows:
        if (origin not in ("app", "web", "mini") or type(start) is not date
                or type(end) is not date or end <= start):
            raise ValueError("invalid source span")
    db.execute("BEGIN")
    try:
        db.execute((HERE / "schema.sql").read_text(encoding="utf-8"))
        # The schema must have been created here, so no reader sees an intermediate plan.
        db.execute("DELETE FROM source_span")
        db.executemany("INSERT INTO source_span VALUES (?, ?, ?)", rows)
        overlap = db.execute("""
            SELECT 1 FROM source_span
            QUALIFY lag(inactive_from) OVER (PARTITION BY origin ORDER BY active_from) > active_from
            LIMIT 1
        """).fetchone()
        if overlap:
            raise ValueError("overlapping source spans")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def load_batch(db, manifest, path, *, received_on, map_id=None):
    """Use an idle, dedicated writer. Trust the manifest, not the arriving file."""
    m = manifest
    if (type(m.edition) is not int or m.edition < 1 or type(m.visit_day) is not date
            or m.origin not in ("app", "web", "mini") or type(m.row_count) is not int
            or m.row_count < 0):
        raise ValueError("invalid manifest")
    if (type(m.sealed_on) is not date or type(received_on) is not date
            or not m.visit_day < m.sealed_on <= received_on):
        raise ValueError("premature or future seal")
    key = [m.edition, m.visit_day, m.origin]
    with TemporaryDirectory(prefix="visit-batch-") as folder:
        # Hash and scan the same private copy, even if the source is replaced.
        snapshot = Path(folder) / "visits.parquet"
        shutil.copyfile(path, snapshot)
        with snapshot.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != m.digest:
                raise ValueError("digest mismatch")
        db.execute("BEGIN")
        try:
            if not db.execute("""
                SELECT 1 FROM source_span
                WHERE origin=? AND active_from<=? AND inactive_from>?
            """, [m.origin, m.visit_day, m.visit_day]).fetchone():
                raise ValueError("source not scheduled for visit day")
            # Check the edition and input mode even for an exact file retry.
            if mapping_for(db, m.edition, received_on) != map_id:
                raise ValueError("wrong account map")
            old = db.execute("""
                SELECT row_count, digest, sealed_on FROM receipt
                WHERE edition=? AND visit_day=? AND origin=?
            """, key).fetchone()
            if old is not None:
                if old != (m.row_count, m.digest, m.sealed_on):
                    raise ValueError("conflicting delivery")
                db.execute("COMMIT")
                return "REPLAY"

            db.execute("INSERT INTO receipt VALUES (?,?,?,?,?,?,?)",
                       key + [m.row_count, m.digest, m.sealed_on, received_on])
            db.execute("""
                CREATE TEMP TABLE incoming AS
                SELECT * FROM read_parquet(?, hive_partitioning=false)
            """, [str(snapshot)])
            expected = COLUMNS if map_id is None else COLUMNS[:-1] + [("local_id", "VARCHAR")]
            timed = map_id is not None and account_table(db) == "account_span"
            if timed:
                expected += [("occurred_us", "BIGINT")]
            if [row[:2] for row in db.execute("DESCRIBE incoming").fetchall()] != expected:
                raise ValueError("wrong columns")
            counts = db.execute("""
                SELECT count(*), count(*) FILTER (
                    WHERE edition IS DISTINCT FROM ? OR visit_day IS DISTINCT FROM ?
                       OR origin IS DISTINCT FROM ?)
                FROM incoming
            """, key).fetchone()
            if counts != (m.row_count, 0):
                raise ValueError("wrong count or partition")
            if map_id is None:
                db.execute("INSERT INTO visits BY NAME SELECT * FROM incoming")
            elif timed:
                insert_at_visit(db, m.visit_day)
            else:
                insert_mapped(db)
            db.execute("DROP TABLE incoming")
            db.execute("COMMIT")
            return "LOADED"
        except BaseException:
            db.execute("ROLLBACK")
            raise


def validate_report(edition, start, end, today, n):
    if (type(edition) is not int or edition < 1 or type(n) is not int
            or n not in (1, 3, 7, 14, 30) or any(type(d) is not date for d in (start, end, today))
            or start >= end):
        raise ValueError("invalid report parameters")


def report(db, edition, start, end, today, n=30):
    validate_report(edition, start, end, today, n)
    return db.execute(REPORT, [edition, start, end, today, n]).fetchall()
