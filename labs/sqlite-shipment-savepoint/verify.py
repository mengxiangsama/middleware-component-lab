"""Run the shipment line savepoint example against real, temporary SQLite files."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

SCHEMA = """
CREATE TABLE shipment_line (ref TEXT PRIMARY KEY NOT NULL);
CREATE TABLE quantity (
    ref TEXT PRIMARY KEY NOT NULL REFERENCES shipment_line(ref),
    units INTEGER NOT NULL CHECK (units > 0)
);
CREATE TABLE rejected (row_no INTEGER PRIMARY KEY, ref TEXT NOT NULL);
"""
ROWS = [(2, "000123-1", 2), (3, "000123-2", 0), (4, "000123-3", 1)]


def import_rows(db, rows, before_commit):
    db.execute("BEGIN IMMEDIATE")
    try:
        for row_no, ref, units in rows:
            db.execute("SAVEPOINT one_line")
            db.execute("INSERT INTO shipment_line VALUES (?)", (ref,))
            try:
                db.execute("INSERT INTO quantity VALUES (?, ?)", (ref, units))
            except sqlite3.IntegrityError as err:
                # Only the expected row-level constraint in this known schema.
                if err.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_CHECK:
                    raise
                db.execute("ROLLBACK TO one_line")
                db.execute("RELEASE one_line")
                db.execute("INSERT INTO rejected VALUES (?, ?)", (row_no, ref))
            else:
                db.execute("RELEASE one_line")
        before_commit()
        db.execute("COMMIT")
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def snapshot(db):
    return (
        db.execute("SELECT ref FROM shipment_line ORDER BY ref").fetchall(),
        db.execute("SELECT ref, units FROM quantity ORDER BY ref").fetchall(),
        db.execute("SELECT row_no, ref FROM rejected ORDER BY row_no").fetchall(),
    )


def main():
    with TemporaryDirectory(prefix="shipment-savepoint-") as directory:
        path = Path(directory) / "warehouse.db"
        with closing(sqlite3.connect(path, isolation_level=None)) as writer:
            writer.execute("PRAGMA foreign_keys = ON")
            writer.executescript(SCHEMA)
            with closing(sqlite3.connect(path)) as reader:
                empty = ([], [], [])

                def before_commit():
                    # Released inner savepoints have not committed the batch.
                    assert snapshot(reader) == empty

                import_rows(writer, ROWS, before_commit)
                expected = (
                    [("000123-1",), ("000123-3",)],
                    [("000123-1", 2), ("000123-3", 1)],
                    [(3, "000123-2")],
                )
                assert snapshot(reader) == expected, snapshot(reader)
                try:
                    import_rows(writer, [
                        (5, "000124-1", 3),
                        (6, "000124-2", 0),
                        (7, "000123-1", 1),
                    ], lambda: None)
                except sqlite3.IntegrityError as err:
                    assert err.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY
                else:
                    raise AssertionError("unexpected duplicate import success")
                assert snapshot(reader) == expected, snapshot(reader)
                assert reader.execute("PRAGMA foreign_key_check").fetchall() == []
        print(f"SQLite {sqlite3.sqlite_version}: hidden before commit; "
              "2 lines, 1 rejection after commit; duplicate batch rolled back")
    assert not path.parent.exists()


if __name__ == "__main__":
    main()
