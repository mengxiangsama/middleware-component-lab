"""Small SQLite import: bulk insert, read durable receipts by source row."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

SCHEMA = """
CREATE TABLE shipment(ref TEXT NOT NULL PRIMARY KEY) STRICT;
CREATE TABLE parcel(
    id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL, line_no INTEGER NOT NULL,
    shipment_ref TEXT NOT NULL REFERENCES shipment(ref) DEFERRABLE INITIALLY DEFERRED,
    cents INTEGER NOT NULL CHECK(cents >= 0),
    UNIQUE(batch_id,line_no)
) STRICT;
CREATE INDEX parcel_shipment ON parcel(shipment_ref);
"""
INSERT = "INSERT INTO parcel(batch_id,line_no,shipment_ref,cents) VALUES(?,?,?,?)"
READ = """SELECT line_no,shipment_ref,cents,id
          FROM parcel WHERE batch_id=? ORDER BY line_no"""


def connect(path):
    # Own explicit transactions; enable constraints before opening one.
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA foreign_keys=ON")
    assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
    return db


def import_batch(db, batch_id, entries):
    # This entry point owns its connection's transaction and accepts small batches only.
    if not batch_id or not 1 <= len(entries) <= 1000:
        raise ValueError("invalid batch")
    entries = sorted(entries, key=lambda row: row[0])
    if entries[0][0] < 1 or len({row[0] for row in entries}) != len(entries):
        raise ValueError("source line must be positive and unique")
    db.execute("BEGIN IMMEDIATE")
    try:
        rows = db.execute(READ, (batch_id,)).fetchall()
        if not rows:
            db.executemany(INSERT, [(batch_id, *row) for row in entries])
            rows = db.execute(READ, (batch_id,)).fetchall()
        if [row[:3] for row in rows] != entries:
            raise ValueError("same batch ID, different input")
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    return [(line, parcel_id) for line, _, _, parcel_id in rows]


def verify(path):
    with closing(connect(path)) as writer, closing(connect(path)) as observer:
        writer.executescript(SCHEMA)
        writer.execute("INSERT INTO shipment VALUES ('S-42')")
        entries = [(9, "S-42", 200), (2, "S-42", 100)]
        writer.execute("BEGIN IMMEDIATE")
        try:
            wrong = writer.executemany(INSERT + " RETURNING line_no,id",
                                       [("OLD", *row) for row in entries]).fetchall()
            assert wrong == [], wrong  # documented discard behavior
            print("executemany RETURNING produced no receipts")
        except sqlite3.InterfaceError:
            assert writer.execute(READ, ("OLD",)).fetchall() == [(9, "S-42", 200, 1)]
            print("executemany RETURNING raised InterfaceError after inserting the first row")
        finally:
            assert observer.execute(READ, ("OLD",)).fetchall() == []
            writer.execute("ROLLBACK")
        assert observer.execute(READ, ("OLD",)).fetchall() == []

        first = import_batch(writer, "NEW", entries)
        assert first == [(2, 1), (9, 2)], first
        assert import_batch(writer, "NEW", entries[::-1]) == first
        try:
            import_batch(writer, "NEW", [(2, "S-42", 999)])
        except ValueError:
            pass
        else:
            raise AssertionError("changed batch must fail")
        assert [(line, row_id) for line, _, _, row_id in observer.execute(READ, ("NEW",))] == first

        # RETURNING is not proof of commit: an orphan can already have an ID.
        writer.execute("BEGIN IMMEDIATE")
        provisional = writer.execute(INSERT + " RETURNING id", ("BAD", 1, "MISSING", 900)).fetchall()
        assert provisional == [(3,)]
        assert observer.execute(READ, ("BAD",)).fetchall() == []
        try:
            writer.execute("COMMIT")
        except sqlite3.IntegrityError:
            assert writer.in_transaction
            writer.execute("ROLLBACK")
        else:
            raise AssertionError("orphan must fail on commit")

        try:
            import_batch(writer, "BAD", [(1, "S-42", 100), (2, "MISSING", 200)])
        except sqlite3.IntegrityError:
            assert not writer.in_transaction
        else:
            raise AssertionError("must not return a receipt before successful commit")
        assert observer.execute(READ, ("BAD",)).fetchall() == []
        writer.execute("INSERT INTO shipment VALUES ('MISSING')")
        repaired = import_batch(writer, "BAD", [(1, "S-42", 100), (2, "MISSING", 200)])
        assert repaired == [(1, 3), (2, 4)]
        assert [(line, row_id) for line, _, _, row_id in observer.execute(READ, ("BAD",))] == repaired
        print(f"SQLite {sqlite3.sqlite_version}: failed/unsupported receipt path rolled back")
        print(f"Committed line/ID pairs {first}; replay identical; changed input rejected")
        print(f"Deferred FK: provisional ID {provisional[0][0]}, 0 rows after rollback; repaired {repaired}")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run with assertions enabled")
    with TemporaryDirectory(prefix="parcel-receipt-") as folder:
        verify(Path(folder) / "parcel.sqlite")
