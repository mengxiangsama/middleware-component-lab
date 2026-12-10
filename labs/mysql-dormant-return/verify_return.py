import signal
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pymysql
from verify import interrupt, main

SQL = Path(__file__).with_name("returns.sql").read_text()


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        def run(sql, params=None):
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else ()

        print("MySQL", run("SELECT VERSION()")[0][0])
        run("CREATE DATABASE dormant_return")
        run("USE dormant_return")
        run("""CREATE TABLE visits (
                 event_id INT PRIMARY KEY, member_id INT NOT NULL,
                 biz_day DATE NOT NULL, visited_at DATETIME(3) NOT NULL,
                 INDEX member_day (member_id,biz_day)
               ) ENGINE=InnoDB""")
        run("""CREATE TABLE captures (
                 capture_id INT PRIMARY KEY, member_id INT NOT NULL, amount_cent INT NOT NULL,
                 biz_day DATE NOT NULL, captured_at DATETIME(3) NOT NULL,
                 INDEX member_day_clock (member_id,biz_day,captured_at)
               ) ENGINE=InnoDB""")
        run("""CREATE TABLE close_day (
                 biz_day DATE PRIMARY KEY, visits_closed BOOLEAN NOT NULL,
                 payments_closed BOOLEAN NOT NULL
               ) ENGINE=InnoDB""")
        day = date(2026, 12, 2)
        missing = date(2026, 11, 19)
        cur.executemany("INSERT INTO close_day VALUES (%s,%s,%s)", [
            (day - timedelta(days=i), 1, 0) for i in range(31)
            if day - timedelta(days=i) != missing
        ])
        run("""INSERT INTO visits VALUES
               (11,1,'2026-11-01','2026-11-01 12:00:00'),
               (12,2,'2026-11-02','2026-11-02 12:00:00'),
               (13,3,'2026-11-01','2026-11-01 12:00:00'),
               (15,5,'2026-11-01','2026-11-01 12:00:00'),
               (21,1,'2026-12-02','2026-12-02 09:00:00'),
               (22,1,'2026-12-02','2026-12-02 12:00:00'),
               (23,2,'2026-12-02','2026-12-02 09:00:00'),
               (24,3,'2026-12-02','2026-12-02 09:00:00'),
               (25,4,'2026-12-02','2026-12-02 09:00:00'),
               (26,5,'2026-12-02','2026-12-02 09:00:00')""")
        run("""INSERT INTO captures VALUES
               (31,1,400,'2026-12-02','2026-12-02 09:00:00.001'),
               (32,1,900,'2026-12-02','2026-12-02 11:00:00'),
               (33,2,400,'2026-12-02','2026-12-02 09:10:00'),
               (34,3,400,'2026-12-02','2026-12-02 08:59:59.999'),
               (35,4,400,'2026-12-02','2026-12-02 10:00:00'),
               (36,5,400,'2026-12-02','2026-12-02 09:00:00'),
               (37,1,999,'2026-12-03','2026-12-03 00:01:00')""")

        def check(v_ready, p_ready, expected):
            rows = run(SQL, {"day": day})
            assert [(r[0], r[-1]) for r in rows] == list(enumerate(expected, start=1)), rows
            assert {(r[2], r[3]) for r in rows} == {(v_ready, p_ready)}, rows
            print(f"coverage visits={v_ready} payments={p_ready}: {expected}")
            return rows

        check(0, 0, ["PENDING_VISITS"] * 5)
        run("INSERT INTO close_day VALUES (%s,1,0)", (missing,))
        check(1, 0, ["PENDING_PAYMENTS", "RECENT", "PENDING_PAYMENTS",
                     "NO_PROVEN_PREVIOUS_VISIT", "PENDING_PAYMENTS"])
        run("UPDATE close_day SET payments_closed=1 WHERE biz_day=%s", (day,))
        final = ["RETURNED_PAID", "RECENT", "RETURNED_NO_LATER_PAYMENT",
                 "NO_PROVEN_PREVIOUS_VISIT", "RETURNED_NO_LATER_PAYMENT"]
        rows = check(1, 1, final)
        assert [r[1] for r in rows] == [date(2026, 11, 1), date(2026, 11, 2),
                                       date(2026, 11, 1), None, date(2026, 11, 1)]
        check(1, 1, final)  # Read-only reruns do not duplicate visited or paid members.

        # A common wrong query cuts history to report dates before computing LAG.
        wrong = run("""WITH d AS (
                          SELECT DISTINCT member_id,biz_day FROM visits WHERE biz_day=%s
                        )
                        SELECT DISTINCT LAG(biz_day) OVER (
                          PARTITION BY member_id ORDER BY biz_day) FROM d""", (day,))
        assert wrong == ((None,),), wrong
        assert run(SQL, {"day": "2026-12-03"}) == ((None, None, 0, 0, None),)
        run("DELETE FROM visits WHERE biz_day=%s", (day,))
        assert run(SQL, {"day": day}) == ((None, None, 1, 1, None),)
        print("date-filter-before-LAG loses history; empty report distinguishes pending from confirmed zero")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
