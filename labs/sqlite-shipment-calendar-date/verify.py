from contextlib import closing
from pathlib import Path
import sqlite3


def expect(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def rows(db):
    return db.execute(
        "SELECT shipment_ref, ship_day FROM shipment_intake ORDER BY shipment_ref"
    ).fetchall()


def main():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE converted(day TEXT NOT NULL CHECK (date(day) IS NOT NULL));
            CREATE TABLE nullable_check(day TEXT NOT NULL CHECK (date(day) = day));
        """)
        db.execute("INSERT INTO converted VALUES ('2026-02-30')")
        expect(db.execute("SELECT date(day) FROM converted").fetchone(), ("2026-03-02",))
        db.execute("INSERT INTO nullable_check VALUES ('2026-13-01')")
        expect(db.execute("SELECT date(day) FROM nullable_check").fetchone(), (None,))
        print("SQLite", sqlite3.sqlite_version, "loose checks accept rollover and unknown date")

        db.executescript(Path(__file__).with_name("schema.sql").read_text())
        insert = "INSERT INTO shipment_intake VALUES (?, ?)"
        previous = [("P0", "2026-02-28")]
        with db:
            db.executemany(insert, previous)
        for day in (
            "2026-02-29", "2026-02-30", "2026-04-31",
            "2026-13-01", "2026-2-03", "0000-01-01",
            "2026-04-01T00:00:00+08:00", "2026-02-28\x00suffix", "", None,
        ):
            try:
                with db:
                    db.executemany(insert, [("P1", "2024-02-29"), ("P2", day)])
            except sqlite3.IntegrityError as error:
                expect(error.sqlite_errorname, "SQLITE_CONSTRAINT_NOTNULL" if day is None
                       else "SQLITE_CONSTRAINT_CHECK")
            else:
                raise AssertionError(f"unexpectedly accepted {day!r}")
            expect(rows(db), previous)
        print("10 invalid inputs rejected; partial batches leave only P0")

        corrected = [("P1", "2024-02-29"), ("P2", "2026-02-28")]
        with db:
            db.executemany(insert, corrected)
        expect(rows(db), previous + corrected)
        expect(db.execute("""
            SELECT ship_day, count(*) FROM shipment_intake
            GROUP BY ship_day ORDER BY ship_day
        """).fetchall(), [("2024-02-29", 1), ("2026-02-28", 2)])
        try:
            with db:
                db.executemany(insert, corrected)
        except sqlite3.IntegrityError as error:
            expect(error.sqlite_errorname, "SQLITE_CONSTRAINT_PRIMARYKEY")
        else:
            raise AssertionError("replay unexpectedly accepted")
        expect(rows(db), previous + corrected)
        print("corrected batch: 1 leap-day and 2 Feb-28 shipments; replay adds 0")


if __name__ == "__main__":
    main()
