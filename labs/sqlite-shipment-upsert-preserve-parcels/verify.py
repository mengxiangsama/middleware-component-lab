from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile

SCHEMA = """
CREATE TABLE shipment (
    id INTEGER PRIMARY KEY,
    tracking TEXT NOT NULL UNIQUE,
    rev INTEGER NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE parcel (
    id INTEGER PRIMARY KEY,
    shipment_id INTEGER NOT NULL REFERENCES shipment(id) ON DELETE CASCADE,
    units INTEGER NOT NULL CHECK (units > 0)
);
CREATE INDEX parcel_parent ON parcel(shipment_id);
INSERT INTO shipment VALUES (501, '000021', 1, 'accepted');
INSERT INTO parcel VALUES (101, 501, 2), (102, 501, 5);
"""

REPLACE = "INSERT OR REPLACE INTO shipment(id, tracking, rev, status) VALUES (?, ?, ?, ?)"
UPSERT = """
INSERT INTO shipment(id, tracking, rev, status) VALUES (?, ?, ?, ?)
ON CONFLICT(tracking) DO UPDATE SET rev = excluded.rev, status = excluded.status
WHERE excluded.rev > shipment.rev
"""


def connect(db, *, timeout=5.0):
    con = sqlite3.connect(db, timeout=timeout)
    con.execute("PRAGMA foreign_keys = ON")
    assert con.execute("PRAGMA foreign_keys").fetchone() == (1,)
    return con


def outcome(db):
    with closing(connect(db)) as reader:
        header = reader.execute("SELECT id, tracking, rev, status FROM shipment").fetchone()
        parcels = reader.execute("SELECT id, units FROM parcel ORDER BY id").fetchall()
        orphans = reader.execute("PRAGMA foreign_key_check").fetchall()
        return header, parcels, sum(units for _, units in parcels), orphans


def main():
    print("SQLite", sqlite3.sqlite_version)
    with tempfile.TemporaryDirectory(prefix="sqlite-shipment-upsert-") as tmp:
        for mode, stmt in (("replace", REPLACE), ("upsert", UPSERT)):
            db = Path(tmp) / f"{mode}.db"
            with closing(connect(db)) as writer:
                writer.executescript(SCHEMA)
                assert outcome(db) == ((501, "000021", 1, "accepted"), [(101, 2), (102, 5)], 7, [])
                writer.execute(stmt, (501, "000021", 2, "scanned"))
                writer.commit()

                seen = outcome(db)
                print(mode, "after commit:", seen)
                parcels = [] if mode == "replace" else [(101, 2), (102, 5)]
                assert seen == ((501, "000021", 2, "scanned"), parcels, 0 if mode == "replace" else 7, [])
                if mode == "upsert":
                    writer.execute(stmt, (501, "000021", 1, "accepted"))
                    writer.commit()
                    assert outcome(db) == seen
                    print("stale revision ignored; both parcels and 7 units are preserved")


if __name__ == "__main__":
    main()
