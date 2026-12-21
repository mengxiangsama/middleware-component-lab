"""Single-writer DuckDB snapshot for one trusted stream of complete shipment lists."""
from dataclasses import dataclass
from pathlib import Path
import re

import duckdb


@dataclass(frozen=True)
class ZeroConfirmation:
    """Facts from an independently verified closure, never from the uploaded file."""
    stream: str
    revision: int
    approval: str
    status: str
    tickets: int
    units: int


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value) is not None


def initialize(database, *, stream=None):
    """New file only. Omit the stream to keep the non-empty-only contract."""
    if stream is not None and not identifier(stream):
        raise ValueError("invalid stream")
    with duckdb.connect(str(database)) as db:
        db.begin()
        db.execute("""CREATE TABLE shipments(
            revision BIGINT NOT NULL, tracking VARCHAR NOT NULL, units INTEGER NOT NULL,
            warehouse VARCHAR NOT NULL, PRIMARY KEY (revision, tracking))""")
        db.execute("CREATE TABLE report_scope(stream VARCHAR NOT NULL)")
        if stream is not None:
            db.execute("INSERT INTO report_scope VALUES (?)", [stream])
        db.execute("""CREATE TABLE releases(
            revision BIGINT PRIMARY KEY, zero_approval VARCHAR UNIQUE)""")
        db.execute("""CREATE VIEW latest_release AS
            SELECT * FROM releases ORDER BY revision DESC LIMIT 1""")
        db.execute("""CREATE VIEW current_shipments AS
            SELECT * FROM shipments WHERE revision = (SELECT revision FROM latest_release)""")
        db.execute("""CREATE VIEW current_report AS
            SELECT r.revision, r.zero_approval, count(s.tracking) AS tickets,
                   coalesce(sum(s.units), 0) AS units
            FROM latest_release r LEFT JOIN shipments s ON s.revision = r.revision
            GROUP BY r.revision, r.zero_approval""")
        db.commit()


def check_zero(db, path, revision, confirmation):
    if confirmation is None:
        raise ValueError("empty manifest")
    if (not isinstance(confirmation, ZeroConfirmation)
            or not identifier(confirmation.stream) or not identifier(confirmation.approval)
            or type(confirmation.revision) is not int or confirmation.revision != revision
            or confirmation.status != "SEALED"
            or type(confirmation.tickets) is not int or confirmation.tickets != 0
            or type(confirmation.units) is not int or confirmation.units != 0
            or db.execute("SELECT stream FROM report_scope").fetchall() != [(confirmation.stream,)]):
        raise ValueError("invalid zero confirmation")
    # A permissive CSV scan can skip every bad line. Accept exactly one canonical
    # header with its line ending, including a bounded check for a trailing byte.
    header = b"tracking,units,warehouse"
    with path.open("rb") as source:
        if source.read(len(header) + 3) not in (header + b"\n", header + b"\r\n"):
            raise ValueError("expected header-only CSV")
    return confirmation.approval


def compare(db, actual):
    # Only internal table names; never interpolate a file path or a business identifier.
    if actual not in ("staged", "current_shipments"):
        raise ValueError("unexpected relation")
    rows = f"SELECT tracking, units, warehouse FROM {actual}"
    missing, extra = db.execute(f"""
        SELECT (SELECT count(*) FROM (SELECT * FROM expected EXCEPT ALL {rows})),
               (SELECT count(*) FROM ({rows} EXCEPT ALL SELECT * FROM expected))
        """).fetchone()
    if missing or extra:
        raise ValueError(f"{actual}: missing={missing} extra={extra}")


def stage_lines(db, path, expected):
    for tracking, units, warehouse in expected:
        if (not isinstance(tracking, str) or not re.fullmatch("[0-9]+", tracking)
                or type(units) is not int or not 0 < units < 2**31
                or not isinstance(warehouse, str) or not warehouse.strip()):
            raise ValueError("invalid manifest")
    db.execute("""CREATE TEMP TABLE expected(
        tracking VARCHAR PRIMARY KEY, units INTEGER, warehouse VARCHAR)""")
    db.executemany("INSERT INTO expected VALUES (?, ?, ?)", expected)

    # Scan once, including the header. Keep quantities as text until the format is checked.
    db.execute("""CREATE TEMP TABLE raw_input AS
        SELECT * FROM read_csv(?, header=false, auto_detect=false, delim=',',
          columns={'tracking':'VARCHAR','units':'VARCHAR','warehouse':'VARCHAR'},
          parallel=false, store_rejects=true) WITH ORDINALITY""", [str(path)])
    if db.execute("SELECT count(*) FROM reject_errors").fetchone()[0]:
        raise ValueError("CSV parse error")
    header = db.execute("""SELECT tracking, units, warehouse
                           FROM raw_input WHERE ordinality=1""").fetchone()
    if header != ("tracking", "units", "warehouse"):
        raise ValueError("unexpected CSV header")
    db.execute("""CREATE TEMP TABLE staged AS
        SELECT tracking, CASE WHEN regexp_full_match(units, '[1-9][0-9]*')
                   THEN try_cast(units AS INTEGER) END AS units, warehouse
        FROM raw_input WHERE ordinality > 1""")
    compare(db, "staged")


def stage(db, path, revision, manifest, *, zero=None):
    """Use a fresh connection in a caller-owned transaction. Commit only on success."""
    if type(revision) is not int or not 0 < revision < 2**63:
        raise ValueError("invalid revision")
    path = Path(path).resolve(strict=True)
    if not path.is_file() or any(c in str(path) for c in "*?[]"):
        raise ValueError("expected a single local CSV")
    expected = list(manifest)
    approval = None
    if expected:
        if zero is not None:
            raise ValueError("nonempty manifest with zero confirmation")
        stage_lines(db, path, expected)
    else:
        approval = check_zero(db, path, revision, zero)

    latest = db.execute("SELECT revision, zero_approval FROM latest_release").fetchone()
    if latest and revision < latest[0]:
        raise ValueError("stale revision")
    if latest and revision == latest[0]:
        if approval != latest[1]:
            raise ValueError("conflicting release")
        if expected:
            compare(db, "current_shipments")
        return "replay"
    db.execute("INSERT INTO releases VALUES (?, ?)", [revision, approval])
    if expected:
        db.execute("INSERT INTO shipments SELECT ?, * FROM staged", [revision])
    return "new"


def publish(database, path, revision, manifest, *, zero=None):
    # A private connection has no previous reject tables. Closing on exception rolls back.
    with duckdb.connect(str(database)) as db:
        db.begin()
        result = stage(db, path, revision, manifest, zero=zero)
        db.commit()
        return result
