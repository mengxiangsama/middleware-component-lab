"""Reconcile frozen shipment sets for due warehouse shifts on one machine."""
import sqlite3
from contextlib import closing
from time import time

DDL = """
CREATE TABLE shift(
    id TEXT PRIMARY KEY NOT NULL,
    due_utc INTEGER NOT NULL,
    sealed INTEGER NOT NULL DEFAULT 0 CHECK (sealed IN (0,1))
);
CREATE TABLE ticket(
    shift_id TEXT NOT NULL REFERENCES shift(id),
    side TEXT NOT NULL CHECK (side IN ('expected','scanned')),
    code TEXT NOT NULL,
    PRIMARY KEY(shift_id, side, code)
);
CREATE TABLE receipt(
    shift_id TEXT PRIMARY KEY NOT NULL REFERENCES shift(id),
    missing INTEGER NOT NULL,
    unexpected INTEGER NOT NULL
);
"""

# Count both directions. A swapped tracking number leaves row counts unchanged.
INSERT = """
INSERT INTO receipt(shift_id, missing, unexpected)
SELECT :shift,
       count(*) FILTER (WHERE a.side='expected'),
       count(*) FILTER (WHERE a.side='scanned')
FROM ticket a
WHERE a.shift_id=:shift AND NOT EXISTS (
    SELECT 1 FROM ticket b
    WHERE b.shift_id=a.shift_id AND b.code=a.code AND b.side<>a.side
)
"""


def sweep(path, cutoff=None):
    """Return newly written shift IDs. A completed sweep need not mean full coverage."""
    if cutoff is None:
        cutoff = int(time())
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            due = db.execute("""
                SELECT s.id FROM shift s
                WHERE s.due_utc<=? AND s.sealed=1
                  AND NOT EXISTS (SELECT 1 FROM receipt r WHERE r.shift_id=s.id)
                ORDER BY s.due_utc, s.id
            """, (cutoff,)).fetchall()
            for (shift_id,) in due:
                db.execute(INSERT, {"shift": shift_id})
        return [row[0] for row in due]
