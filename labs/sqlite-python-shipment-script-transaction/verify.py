from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

SCHEMA = """
CREATE TABLE batches(id TEXT PRIMARY KEY, status TEXT NOT NULL);
CREATE TABLE parcels(batch_id TEXT NOT NULL, tracking TEXT NOT NULL,
                     units INTEGER NOT NULL CHECK(units > 0),
                     PRIMARY KEY(batch_id, tracking));
"""
PENDING = "INSERT INTO batches VALUES (?, 'READY')"
PARCEL = "INSERT INTO parcels VALUES (?, ?, ?)"
STATIC_BAD = """INSERT INTO parcels VALUES ('new','000021',2);
INSERT INTO parcels VALUES ('new','000022',0);"""


def snapshot(path):
    with closing(sqlite3.connect(path)) as reader:
        return (
            reader.execute("SELECT id,status FROM batches ORDER BY id").fetchall(),
            reader.execute("SELECT batch_id,tracking,units FROM parcels ORDER BY 1,2").fetchall(),
        )


def run_case(path, unsafe=False):
    with closing(sqlite3.connect(path, autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL)) as db:
        db.executescript(SCHEMA)
        with db:
            db.execute(PENDING, ("old",))
            db.execute(PARCEL, ("old", "000011", 1))
        old = ([("old", "READY")], [("old", "000011", 1)])
        assert snapshot(path) == old
        try:
            with db:
                db.execute(PENDING, ("new",))
                assert db.in_transaction
                assert snapshot(path) == old
                if unsafe:
                    db.executescript(STATIC_BAD)
                else:
                    db.executemany(PARCEL, [("new", "000021", 2), ("new", "000022", 0)])
        except sqlite3.IntegrityError as exc:
            assert exc.sqlite_errorname == "SQLITE_CONSTRAINT_CHECK", exc
        else:
            raise AssertionError("zero units unexpectedly accepted")
        assert not db.in_transaction
        new_headers = [("new", "READY"), ("old", "READY")]
        if unsafe:
            assert snapshot(path) == (new_headers, [("new", "000021", 2), *old[1]])
            print("legacy executescript: failed batch is still READY; partial units=2")
        else:
            assert snapshot(path) == old
            print("bound statements: failed batch absent; old units=1")
            with db:
                db.execute(PENDING, ("new",))
                db.executemany(PARCEL, [("new", "000021", 2), ("new", "000022", 5)])
            assert snapshot(path) == (
                new_headers, [("new", "000021", 2), ("new", "000022", 5), *old[1]]
            )
            print("corrected retry: new READY, two text tracking IDs, units=7; old units=1")


with TemporaryDirectory(prefix="sqlite-shipment-transaction-") as root:
    print(f"Python {sys.version.split()[0]}, SQLite {sqlite3.sqlite_version}")
    run_case(Path(root) / "unsafe.db", unsafe=True)
    run_case(Path(root) / "safe.db")
