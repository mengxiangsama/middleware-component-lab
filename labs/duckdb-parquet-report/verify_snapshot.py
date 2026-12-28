"""Full re-export in one day directory. Use real Parquet files and reopen DuckDB."""
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from snapshot import publish
from verify import REPORT


def run(root):
    day = date(2026, 11, 24)
    folder = root / f"order_day={day}"
    folder.mkdir()
    store = str(root / "report.duckdb")
    query = """SELECT channel,count(*),sum(amount_cents) FROM published
               WHERE business_day=? GROUP BY channel ORDER BY channel"""
    with closing(duckdb.connect(store)) as db:
        db.execute("SET threads=1")

        def part(name, revision, rows):
            path = folder / (name + ".parquet")
            db.execute("""CREATE OR REPLACE TEMP TABLE src(business_day DATE, revision BIGINT,
                       order_id VARCHAR, channel VARCHAR, amount_cents BIGINT)""")
            db.executemany("INSERT INTO src VALUES (?,?,?,?,?)", [(day, revision, *row) for row in rows])
            db.execute("COPY src TO ? (FORMAT PARQUET)", [str(path)])
            return path

        old = part("old", 1, [("A", "app", 1200), ("B", "web", 700)])
        assert publish(db, day, 1, [old], 2, 1900) == "published"
        a = part("new-a", 2, [("A", "app", 1000)])
        b = part("new-b", 2, [("B", "web", 700)])
        unsafe = db.execute(REPORT, [str(folder / "*.parquet")]).fetchall()
        assert unsafe == [("app", 2, 2200), ("web", 2, 1400)]
        print("same-day glob: 4 orders 3600 cents; previous publication: 2 orders 1900 cents")

        def blocked(rev, files, cents, reason):
            try:
                publish(db, day, rev, files, 2, cents)
            except ValueError as exc:
                assert reason in str(exc), exc
                return
            raise AssertionError("snapshot accepted")

        blocked(2, [a], 1700, "incomplete")
        blocked(2, [a, a], 2000, "invalid")
        blocked(2, [a, part("duplicate", 2, [("A", "web", 700)])], 1700, "incomplete")
        assert db.execute(query, [day]).fetchall() == [("app", 1, 1200), ("web", 1, 700)]
        assert publish(db, day, 2, [a, b], 2, 1700) == "published"
        assert publish(db, day, 2, [b, a], 2, 1700) == "replay"
        blocked(1, [old], 1900, "stale")
        blocked(2, [a, part("other", 2, [("C", "web", 700)])], 1700, "conflict")
        # Force the insert after DELETE to fail with a unique constraint.
        db.execute("CREATE UNIQUE INDEX fault ON published(channel)")
        bad = part("fault", 3, [("A", "app", 1000), ("B", "app", 700)])
        try:
            publish(db, day, 3, [bad], 2, 1700)
        except duckdb.ConstraintException:
            pass
        else:
            raise AssertionError("expected injected write failure")
        db.execute("DROP INDEX fault")
        print("partial, duplicate, stale, equal-total conflict blocked; insert failure rolled back")
    with closing(duckdb.connect(store)) as db:
        assert db.execute(query, [day]).fetchall() == [("app", 1, 1000), ("web", 1, 700)]
        assert db.execute("SELECT revision,order_id FROM published ORDER BY order_id").fetchall() == [
            (2, "A"), (2, "B")]
        print("reopened revision=2 orders=A,B cents=1700; reordered replay stable")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as root:
        run(Path(root))
