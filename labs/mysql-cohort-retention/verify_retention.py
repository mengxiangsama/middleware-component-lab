"""Real MySQL fixture for exact-day retention and atomic day completion."""
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql

from verify import interrupt, main


HERE = Path(__file__).parent
QUERY = (HERE / "retention.sql").read_text()
ARGS = ("2026-11-01", "2026-12-01", "2026-12-10")


def query(db, args=ARGS, *, ungated=False):
    sql = QUERY
    if ungated:
        # Misleading comparison: use the same exact-day join but treat every day as fully observed.
        term = "c.activity_day IS NOT NULL AND t.target_day<t.current_day"
        assert QUERY.count(term) == 1
        sql = QUERY.replace(term, "TRUE")
    with db.cursor(pymysql.cursors.DictCursor) as c:
        c.execute(sql, args)
        return {(r["signup_day"], r["day_n"]): r for r in c.fetchall()}


def check(r, size, observed, retained, pct, obs_cohorts, sel_cohorts):
    assert tuple(r[k] for k in ("cohort_size", "observed_signups", "retained_n",
                                "retention_pct", "observed_cohorts", "selected_cohorts")) == (
        size, observed, retained, None if pct is None else Decimal(pct), obs_cohorts, sel_cohorts
    ), r


def d(month, day):
    return date(2026, month, day)


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as c:
        c.execute("SELECT VERSION()")
        print("MySQL", c.fetchone()[0], flush=True)
        c.execute("CREATE DATABASE lab_retention")
    lab = dict(cfg, database="lab_retention")
    with closing(pymysql.connect(**lab)) as writer, closing(pymysql.connect(**lab)) as reader, writer.cursor() as c:
        for ddl in (HERE / "schema.sql").read_text().split(";"):
            if ddl.strip():
                c.execute(ddl)
        c.executemany("INSERT INTO signup_fact VALUES (%s,%s)", [
            (1, d(11, 7)), (2, d(11, 7)), (3, d(11, 8)), (4, d(11, 9)),
            (5, d(11, 10)), (6, d(11, 10)), (7, d(11, 10)), (8, d(11, 11)),
            (9, d(12, 1)),  # Not a November registration; visits do not expand this cohort filter.
        ])
        insert = "INSERT INTO visit_fact VALUES (%s,%s,%s)"
        c.executemany(insert, [
            (1, 1, d(12, 7)), (2, 1, d(12, 7)),  # Duplicate member on exact D30.
            (3, 2, d(12, 6)),  # D29, not retained on D30.
            (4, 3, d(12, 7)),  # Another member's D29 is not their D30.
            (5, 5, d(12, 10)),  # Partial day, observed activity but not final.
            (6, 9, d(12, 7)),  # December signup outside scope.
            (7, 1, d(11, 8)),  # A true exact D1.
            (8, 2, d(11, 9)),  # D2 is not a D1 return.
        ])
        c.executemany("INSERT INTO activity_complete VALUES (%s)", [
            (d(11, 8),), (d(12, 7),), (d(12, 8),),
            (d(12, 11),),  # Deliberately inconsistent future complete marker; still not reportable.
        ])

        old = query(reader, ("2026-11-01", "2026-11-11", ARGS[2]), ungated=True)
        assert [old[d(11, i), 30]["retention_pct"] for i in range(7, 11)] == [
            Decimal("50.00"), Decimal("0.00"), Decimal("0.00"), Decimal("33.33")]
        check(old[None, 30], 7, 7, 2, "28.57", 4, 4)

        before = query(reader)
        assert {h for day, h in before if day is None} == {1, 3, 7, 14, 30}
        assert all(day is None or day.month == 11 for day, _ in before)
        assert before[d(11, 7), 30]["target_day"] == d(12, 7)
        check(before[d(11, 7), 30], 2, 2, 1, "50.00", 1, 1)
        check(before[d(11, 8), 30], 1, 1, 0, "0.00", 1, 1)
        check(before[d(11, 9), 30], 1, None, None, None, 0, 1)
        check(before[d(11, 10), 30], 3, None, None, None, 0, 1)
        check(before[d(11, 11), 30], 1, None, None, None, 0, 1)
        check(before[d(11, 7), 1], 2, 2, 1, "50.00", 1, 1)
        check(before[None, 30], 8, 3, 1, "33.33", 2, 5)
        check(before[None, 3], 8, None, None, None, 0, 5)
        assert query(reader, ("2026-10-01", "2026-11-01", ARGS[2])) == {}
        print("D30: 50%, real 0%, older missing/present partial/future all NULL; final total 1/3 (33.33%)")

        def stage_batch():
            c.executemany(insert, [(10, 4, d(12, 9)), (11, 4, d(12, 9))])
            c.execute("INSERT INTO activity_complete VALUES (%s)", (d(12, 9),))

        def batch_reads():
            with reader.cursor() as read:
                read.execute("SELECT (SELECT COUNT(*) FROM visit_fact WHERE activity_day=%s), "
                             "(SELECT COUNT(*) FROM activity_complete WHERE activity_day=%s)",
                             (d(12, 9), d(12, 9)))
                return read.fetchone()

        writer.begin()
        try:
            stage_batch()
            assert batch_reads() == (0, 0) and query(reader) == before
        finally:
            writer.rollback()
        assert batch_reads() == (0, 0) and query(reader) == before
        writer.begin()
        try:
            stage_batch()
            assert batch_reads() == (0, 0) and query(reader) == before
            writer.commit()
        except BaseException:
            writer.rollback()
            raise

        assert batch_reads() == (2, 1)
        after = query(reader)
        check(after[d(11, 9), 30], 1, 1, 1, "100.00", 1, 1)
        check(after[None, 30], 8, 4, 2, "50.00", 3, 5)
        assert query(reader) == after  # Same stable facts and markers; recomputation is read-only.
        print("older batch: remains pending through rollback and in-flight write; committed facts and marker make total 2/4 (50%)")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(arg) for arg in sys.argv[1:]), exercise=exercise)
