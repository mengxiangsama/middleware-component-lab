"""Single-writer DuckDB snapshot for one trusted stream of complete shipment lists."""
from pathlib import Path
import re

import duckdb


def initialize(database):
    with duckdb.connect(str(database)) as db:
        db.execute("""CREATE TABLE shipments(
            revision BIGINT NOT NULL, tracking VARCHAR NOT NULL, units INTEGER NOT NULL,
            warehouse VARCHAR NOT NULL, PRIMARY KEY (revision, tracking))""")
        db.execute("""CREATE VIEW current_shipments AS
            SELECT * FROM shipments WHERE revision = (SELECT max(revision) FROM shipments)""")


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


def stage(db, path, revision, manifest):
    """Use a fresh connection in a caller-owned transaction. Commit only on success."""
    if type(revision) is not int or not 0 < revision < 2**63:
        raise ValueError("invalid revision")
    path = Path(path).resolve(strict=True)
    if not path.is_file() or any(c in str(path) for c in "*?[]"):
        raise ValueError("expected a single local CSV")
    expected = list(manifest)
    if not expected:
        raise ValueError("empty manifest")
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
    current = db.execute("SELECT max(revision) FROM shipments").fetchone()[0]
    if current is not None and revision < current:
        raise ValueError("stale revision")
    if revision == current:
        compare(db, "current_shipments")
        return "replay"
    db.execute("INSERT INTO shipments SELECT ?, * FROM staged", [revision])
    return "new"


def publish(database, path, revision, manifest):
    # A private connection has no previous reject tables. Closing on exception rolls back.
    with duckdb.connect(str(database)) as db:
        db.begin()
        result = stage(db, path, revision, manifest)
        db.commit()
        return result
