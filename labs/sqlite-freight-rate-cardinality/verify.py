"""Reject missing or ambiguous tariffs before replacing an offline freight report."""
from contextlib import closing
import sqlite3

SCHEMA = """
CREATE TABLE shipment (
    tracking TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL, service TEXT NOT NULL
);
CREATE TABLE staged_rate (
    line_id INTEGER PRIMARY KEY, account TEXT NOT NULL, service TEXT NOT NULL,
    cents INTEGER NOT NULL CHECK (cents >= 0)
) STRICT;
CREATE TABLE published (
    tracking TEXT PRIMARY KEY NOT NULL, cents INTEGER NOT NULL CHECK (cents >= 0)
) STRICT;
INSERT INTO shipment VALUES ('0007','east','standard'), ('0008','west','pickup'),
                            ('0009','west','standard');
INSERT INTO staged_rate VALUES (1,'east','standard',600),(2,'east','standard',900),
                               (3,'west','pickup',0);
INSERT INTO published VALUES ('0007',1200),('0008',0),('0009',300);
"""

# The old expression conflates no match with free shipping and picks one of many.
UNSAFE = """
SELECT s.tracking, COALESCE((SELECT r.cents FROM staged_rate AS r
  WHERE r.account=s.account AND r.service=s.service ORDER BY r.line_id), 0)
FROM shipment AS s ORDER BY s.tracking
"""

# Count the non-null right-side primary key, not the NULL-extended LEFT JOIN row.
REVIEW = """
SELECT s.tracking, COUNT(r.line_id),
       CASE WHEN COUNT(r.line_id)=1 THEN MIN(r.cents) END
FROM shipment AS s LEFT JOIN staged_rate AS r
  ON r.account=s.account AND r.service=s.service
GROUP BY s.tracking ORDER BY s.tracking
"""

def replace_report(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        rows = db.execute(REVIEW).fetchall()
        defects = [(t, n) for t, n, _ in rows if n != 1]
        if defects:
            db.execute("ROLLBACK")
            return defects
        db.execute("DELETE FROM published")
        db.executemany("INSERT INTO published VALUES (?, ?)",
                       ((t, cents) for t, _, cents in rows))
        db.execute("COMMIT")
        return []
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise

def equal(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: got {actual!r}, expected {expected!r}")
    print(f"{label}: {actual!r}")

def report(db):
    return db.execute("SELECT * FROM published ORDER BY tracking").fetchall()

with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
    print(f"SQLite {sqlite3.sqlite_version}")
    db.executescript(SCHEMA)
    equal("old SQL: 600 from two, missing as zero",
          db.execute(UNSAFE).fetchall(), [("0007", 600), ("0008", 0), ("0009", 0)])
    defects = replace_report(db)
    equal("blocked: ambiguous and missing", defects, [("0007", 2), ("0009", 0)])
    old = [("0007", 1200), ("0008", 0), ("0009", 300)]
    equal("rejected source leaves old report", report(db), old)

    # Simulate the operator submitting one corrected source snapshot.
    db.executescript("""
        BEGIN IMMEDIATE;
        DELETE FROM staged_rate WHERE line_id=1;
        INSERT INTO staged_rate VALUES (4,'west','standard',400);
        COMMIT;
    """)
    db.executescript("""
        CREATE TRIGGER block_report BEFORE INSERT ON published
        WHEN NEW.tracking='0009' BEGIN SELECT RAISE(ABORT, 'report write failed'); END;
    """)
    try:
        replace_report(db)
    except sqlite3.IntegrityError as error:
        equal("controlled write failure", str(error), "report write failed")
    else:
        raise AssertionError("partial write should have failed")
    equal("write failure restores whole old report", report(db), old)
    db.execute("DROP TRIGGER block_report")
    equal("corrected source accepted", replace_report(db), [])
    fixed = [("0007", 900), ("0008", 0), ("0009", 400)]
    equal("published: correct paid and real zero", report(db), fixed)
    equal("repeat same source", replace_report(db), [])
    equal("repeat keeps exactly three shipments", report(db), fixed)
