"""Exercise tariff cardinality, free pickup and atomic report replacement."""
from contextlib import closing
import sqlite3

from freight import SCHEMA, Rejected, replace_report, report

# In the lab these are synthetic dispatch records, independent of the staged rows.
MANIFEST = (("east", "0007", "standard"), ("west", "0008", "pickup"),
            ("west", "0009", "standard"))
OLD = [("east", "0007", "standard", 1200), ("west", "0008", "pickup", 0),
       ("west", "0009", "standard", 300)]
FIXED = [("east", "0007", "standard", 900), ("west", "0008", "pickup", 0),
         ("west", "0009", "standard", 400)]

SEED = """
INSERT INTO shipment VALUES ('east','0007','standard'), ('west','0008','pickup'),
                            ('west','0009','standard');
INSERT INTO staged_rate VALUES (1,'east','standard',600),(2,'east','standard',900),
                               (3,'west','pickup',0);
INSERT INTO published VALUES ('east','0007','standard',1200),('west','0008','pickup',0),
                             ('west','0009','standard',300);
"""
CORRECT = """
BEGIN IMMEDIATE;
DELETE FROM staged_rate WHERE line_id=1;
INSERT INTO staged_rate VALUES (4,'west','standard',400);
COMMIT;
"""

# The old expression conflates no match with free shipping and picks one of many.
UNSAFE = """
SELECT s.tracking, COALESCE((SELECT r.cents FROM staged_rate AS r
  WHERE r.account=s.account AND r.service=s.service ORDER BY r.line_id), 0)
FROM shipment AS s ORDER BY s.tracking
"""


def equal(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: got {actual!r}, expected {expected!r}")
    print(f"{label}: {actual!r}")


def verify():
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        print(f"SQLite {sqlite3.sqlite_version}")
        db.executescript(SCHEMA + SEED)
        equal("old SQL: 600 from two, missing as zero",
              db.execute(UNSAFE).fetchall(), [("0007", 600), ("0008", 0), ("0009", 0)])
        try:
            replace_report(db, MANIFEST)
        except Rejected as error:
            equal("blocked: ambiguous and missing", (error.stage, error.details),
                  ("rates", [("east", "0007", 2), ("west", "0009", 0)]))
        else:
            raise AssertionError("ambiguous and missing tariffs accepted")
        equal("rejected source leaves old report", report(db), OLD)

        db.executescript(CORRECT)
        db.executescript("""
            CREATE TRIGGER block_report BEFORE INSERT ON published
            WHEN NEW.tracking='0009' BEGIN SELECT RAISE(ABORT, 'report write failed'); END;
        """)
        try:
            replace_report(db, MANIFEST)
        except sqlite3.IntegrityError as error:
            equal("controlled write failure", str(error), "report write failed")
        else:
            raise AssertionError("partial write should have failed")
        equal("write failure restores whole old report", report(db), OLD)
        db.execute("DROP TRIGGER block_report")
        replace_report(db, MANIFEST)
        equal("published: correct paid and real zero", report(db), FIXED)
        replace_report(db, MANIFEST)
        equal("repeat keeps exactly three shipments", report(db), FIXED)


if __name__ == "__main__":
    verify()
