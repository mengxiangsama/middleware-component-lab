from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute, interrupt, main


SQL = Path(__file__).with_name("report.sql").read_text()
START = "2026-12-19 00:00:00.000"
TIE = "2026-12-19 10:01:00.110"


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def exercise(config, _):
    with closing(pymysql.connect(**config)) as conn:
        execute(conn, "CREATE DATABASE refund_window")
        conn.select_db("refund_window")
        execute(conn, """CREATE TABLE refund_event(
                    payment_key VARCHAR(12) NOT NULL, seq INT UNSIGNED NOT NULL,
                    effective_at DATETIME(3) NOT NULL, cents INT UNSIGNED NOT NULL,
                    state VARCHAR(12) NOT NULL, PRIMARY KEY(payment_key,seq)
                  ) ENGINE=InnoDB""")
        execute(conn, """INSERT INTO refund_event VALUES
                    ('P1',30,%s,3999,'SUCCESS'),
                    ('P1',10,'2026-12-19 10:00:00.000',1000,'SUCCESS'),
                    ('P1',20,%s,5000,'SUCCESS'),
                    ('P1',25,%s,6000,'UNKNOWN'),
                    ('P2',10,%s,7800,'SUCCESS')""", (TIE, TIE, TIE, TIE))
        default = execute(conn, """SELECT seq, SUM(cents) OVER (ORDER BY effective_at)
                       FROM refund_event WHERE payment_key='P1' AND state='SUCCESS'
                       ORDER BY effective_at,seq""")
        check(default, ((10, 1000), (20, 9999), (30, 9999)))
        p1 = execute(conn, SQL, ("P1", START, 0, 2))
        check(p1, ((10, 1000, 1000), (20, 5000, 6000)))
        p2 = execute(conn, SQL, ("P1", TIE, 20, 2))
        check(p2, ((30, 3999, 9999),))
        check(execute(conn, """SELECT SUM(cents) OVER (ORDER BY effective_at,seq ROWS UNBOUNDED PRECEDING)
                      FROM refund_event WHERE payment_key='P1' AND state='SUCCESS'
                      AND (effective_at,seq) > (%s,20)""", (TIE,)), ((3999,),))
        check([9999 - row[2] for row in p1 + p2], [8999, 3999, 0])
        check(execute(conn, SQL, ("P2", START, 0, 2)), ((10, 7800, 7800),))
        print("timestamp-only total 1000/9999/9999; ordered rows 1000/6000/9999; "
              "page 2 retains 6000 carry-in; unknown refund excluded from successful-total display")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
