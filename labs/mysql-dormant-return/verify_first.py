"""Distinguish a late first visit from a previously active member's return."""
import signal
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pymysql
from verify import interrupt, main
from verify_return import SQL as RETURNS, setup

SQL = Path(__file__).with_name("first-visit.sql").read_text()


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        def run(sql, params=None):
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else ()

        print("MySQL", run("SELECT VERSION()")[0][0])
        setup(run)
        run("CREATE TABLE signup(member_id INT PRIMARY KEY, signup_day DATE NOT NULL) ENGINE=InnoDB")
        run("""INSERT INTO signup VALUES
               (1,'2026-11-01'),(2,'2026-11-01'),(3,'2026-11-02'),
               (4,'2026-10-29'),(5,'2026-11-01')""")
        day = date(2026, 12, 2)
        params = {"day": day}
        start = date(2026, 10, 29)
        missing = date(2026, 10, 30)  # Outside the return query's trailing coverage.
        cur.executemany("INSERT INTO close_day VALUES (%s,1,0)", [
            (start + timedelta(days=i),) for i in range((day - start).days+1)
            if start + timedelta(days=i) != missing
        ])
        run("""INSERT INTO visits VALUES
               (12,2,'2026-11-01','2026-11-01 12:00:00'),
               (21,1,'2026-12-02','2026-12-02 09:00:00'),
               (22,1,'2026-12-02','2026-12-02 10:00:00'),
               (23,2,'2026-12-02','2026-12-02 09:00:00'),
               (24,3,'2026-12-02','2026-12-02 09:00:00'),
               (25,4,'2026-12-02','2026-12-02 09:00:00'),
               (26,5,'2026-12-02','2026-12-02 09:00:00'),
               (27,6,'2026-12-02','2026-12-02 09:00:00')""")
        run("""INSERT INTO captures VALUES
               (31,1,500,'2026-12-02','2026-12-02 09:00:00.001'),
               (32,1,500,'2026-12-02','2026-12-02 11:00:00'),
               (33,2,500,'2026-12-02','2026-12-02 11:00:00'),
               (34,3,500,'2026-12-02','2026-12-02 11:00:00'),
               (35,4,500,'2026-12-02','2026-12-02 11:00:00'),
               (36,5,500,'2026-12-02','2026-12-02 08:59:59.999'),
               (37,6,500,'2026-12-02','2026-12-02 11:00:00')""")

        def check(expected):
            got = run(SQL, params)
            assert got == tuple(enumerate(expected, 1)), got
            print(got)

        end = ["DELAYED_FIRST_VISIT_NO_LATER_PAYMENT", "SIGNUP_UNKNOWN"]
        middle = ["OBSERVED_PRIOR_VISIT", "TOO_SOON", "PENDING_SIGNUP_HISTORY"]
        check(["PENDING_PAYMENTS", *middle, "PENDING_PAYMENTS", "SIGNUP_UNKNOWN"])
        run("UPDATE close_day SET payments_closed=1 WHERE biz_day=%s", (day,))
        check(["DELAYED_FIRST_VISIT_PAID", *middle, *end])
        returned = [member for member, _, v, p, label in run(RETURNS, params)
                    if v and p and label == "RETURNED_PAID"]
        assert returned == [2], returned
        print("Different cohorts on same input: delayed first paid=[1]; established return paid=[2]")

        run("INSERT INTO close_day VALUES (%s,1,0)", (missing,))
        check(["DELAYED_FIRST_VISIT_PAID", *middle[:2], "DELAYED_FIRST_VISIT_PAID", *end])
        # Historical visit published during correction: remove 4 from first-visit cohort.
        conn.begin()
        try:
            run("INSERT INTO visits VALUES (14,4,'2026-10-30','2026-10-30 12:00:00')")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        check(["DELAYED_FIRST_VISIT_PAID", *middle[:2], "OBSERVED_PRIOR_VISIT", *end])
        returned = [member for member, _, v, p, label in run(RETURNS, params)
                    if v and p and label == "RETURNED_PAID"]
        assert returned == [2, 4], returned
        print("After history correction: first paid=[1]; established return paid=[2,4]")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
