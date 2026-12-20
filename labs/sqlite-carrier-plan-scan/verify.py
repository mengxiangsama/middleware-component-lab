"""Read one fixed local SQLite reconciliation batch, then write its work marks."""
from contextlib import closing
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

DDL = """
CREATE TABLE pending (
    id INTEGER PRIMARY KEY, open INTEGER NOT NULL, last_planned INTEGER NOT NULL
);
CREATE INDEX due ON pending(open, last_planned, id);
CREATE TABLE scan (batch TEXT PRIMARY KEY);
CREATE TABLE planned (
    batch TEXT NOT NULL REFERENCES scan(batch), ordinal INTEGER NOT NULL,
    parcel_id INTEGER NOT NULL, PRIMARY KEY(batch, parcel_id), UNIQUE(batch, ordinal)
);
INSERT INTO pending VALUES (7,1,10),(8,1,20),(9,0,3);
"""
TAKE = """
SELECT id FROM pending WHERE open=1 ORDER BY last_planned,id LIMIT ?
"""


def equal(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: {actual!r} != {expected!r}")
    print(f"{label}: {actual!r}")


def run_batch(db, batch, limit, planned_at, fail=False):
    if not 1 <= limit <= 1000:
        raise ValueError("invalid batch bound")
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM scan WHERE batch=?", (batch,)).fetchone():
            ids = [row[0] for row in db.execute(
                "SELECT parcel_id FROM planned WHERE batch=? ORDER BY ordinal", (batch,))]
        else:
            # Exhaust and close the bounded SELECT before modifying its index keys.
            with closing(db.execute(TAKE, (limit,))) as cursor:
                ids = [row[0] for row in cursor.fetchall()]
            db.execute("INSERT INTO scan VALUES (?)", (batch,))
            for ordinal, parcel_id in enumerate(ids):
                db.execute("UPDATE pending SET last_planned=? WHERE id=?", (planned_at, parcel_id))
                db.execute("INSERT INTO planned VALUES (?,?,?)", (batch, ordinal, parcel_id))
                if fail:
                    raise RuntimeError("local plan write failed")
        db.execute("COMMIT")
        return ids
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def state(db):
    return db.execute("SELECT id,last_planned FROM pending ORDER BY id").fetchall()


with TemporaryDirectory(prefix="parcel-batch-") as tmp:
    database = Path(tmp) / "batch.sqlite"
    with closing(sqlite3.connect(database, isolation_level=None)) as db:
        print(f"SQLite {sqlite3.sqlite_version}")
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(DDL)
        db.execute("BEGIN IMMEDIATE")
        seen = []
        with closing(db.execute(TAKE, (3,))) as cursor:
            for (parcel_id,) in cursor:
                seen.append(parcel_id)
                db.execute("UPDATE pending SET last_planned=? WHERE id=?", (100, parcel_id))
        equal("one observed plan revisits the same parcel", seen, [7, 8, 7])
        db.execute("ROLLBACK")
        old = [(7, 10), (8, 20), (9, 3)]
        try:
            run_batch(db, "B001", 3, 100, fail=True)
        except RuntimeError as ex:
            equal("local failure injected", str(ex), "local plan write failed")
        else:
            raise AssertionError("expected local failure")
        equal("failed batch leaves old priority", state(db), old)
        equal("failed batch has no durable receipt", db.execute("SELECT * FROM scan").fetchall(), [])
        equal("failed batch has no plan rows", db.execute("SELECT * FROM planned").fetchall(), [])
        equal("frozen batch visits each open parcel once", run_batch(db, "B001", 3, 100), [7, 8])
        equal("closed parcel untouched", state(db), [(7, 100), (8, 100), (9, 3)])
    with closing(sqlite3.connect(database, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO pending VALUES (6,1,5)")
        equal("old batch replay does not take new arrival", run_batch(db, "B001", 3, 200), [7, 8])
        equal("old replay leaves all check times", state(db), [(6, 5), (7, 100), (8, 100), (9, 3)])
        equal("next batch observes the new arrival first", run_batch(db, "B002", 1, 200), [6])
