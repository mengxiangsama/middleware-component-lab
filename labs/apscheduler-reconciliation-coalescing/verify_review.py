"""An AFTER trigger fails after writing a receipt. Check the committed rows separately."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from periods import DDL, sweep_independent
from verify_periods import at, check, launch


def verify(path):
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.executescript(DDL)
        db.executemany("INSERT INTO shift VALUES (?,?,?)", [
            ("east", at(22), 1), ("west", at(23), 1), ("north", at(24), 1),
            ("future", at(25), 1), ("open", at(23), 0),
        ])
        db.executemany("INSERT INTO ticket VALUES (?,?,?)", [
            ("east", "expected", "001"), ("west", "scanned", "002"),
            ("north", "expected", "003"), ("north", "scanned", "003"),
        ])

        def rows():
            return db.execute("SELECT * FROM receipt ORDER BY shift_id").fetchall()

        db.execute("""CREATE TRIGGER review AFTER INSERT ON receipt
                      WHEN NEW.shift_id='west'
                      BEGIN SELECT RAISE(FAIL, 'shift under review'); END""")
        db.execute("""CREATE TRIGGER other_error AFTER INSERT ON receipt
                      WHEN NEW.shift_id='north'
                      BEGIN SELECT RAISE(FAIL, 'unexpected failure'); END""")
        try:
            sweep_independent(path, at(24))
        except sqlite3.IntegrityError as exc:
            check(str(exc), "unexpected failure")
        else:
            raise AssertionError("unexpected error hidden")
        check(rows(), [])
        print("unknown failure: rollback all")
        db.execute("DROP TRIGGER other_error")

        expected = [("east", 1, 0), ("north", 0, 0)]
        check(launch(path, sweep_independent), (["east", "north"], ["west"]))
        check(rows(), expected)
        check(launch(path, sweep_independent), ([], ["west"]))
        check(rows(), expected)
        print("scheduled: east missing=1, north matched, west held twice")

        db.execute("DROP TRIGGER review")
        check(launch(path, sweep_independent), (["west"], []))
        check(launch(path, sweep_independent), ([], []))
        check(rows(), expected + [("west", 0, 1)])
        print("released: west unexpected=1, replay=0, open and future excluded")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        verify(Path(tmp) / "review.db")
