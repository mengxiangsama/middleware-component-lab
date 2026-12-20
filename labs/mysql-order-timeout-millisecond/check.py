from pathlib import Path
import signal
import sys

import pymysql
from verify import execute, interrupt, main

SQL = Path(__file__).with_name("close.sql").read_text(encoding="utf-8")
T = "2026-12-20 05:00:00."
BAD = SQL.replace("pay_deadline <= CAST(%s AS DATETIME(3))",
                  "TIMESTAMPDIFF(SECOND, pay_deadline, CAST(%s AS DATETIME(3))) >= 0")


def equal(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")


def close(conn, i, now, sql=SQL, tenant="east"):
    with conn.cursor() as c:
        return c.execute(sql, (tenant, i, now))


def exercise(config, _data):
    with pymysql.connect(**dict(config, autocommit=True)) as conn:
        execute(conn, "CREATE DATABASE deadlines")
        execute(conn, "USE deadlines")
        execute(conn, """CREATE TABLE checkout_order (
            tenant VARCHAR(12) NOT NULL, order_id INT NOT NULL,
            state VARCHAR(12) NOT NULL, pay_deadline DATETIME(3) NOT NULL,
            PRIMARY KEY(tenant,order_id),
            KEY due(tenant,state,pay_deadline,order_id)
        ) ENGINE=InnoDB""")
        execute(conn, """INSERT INTO checkout_order VALUES
            ('east',1,'PENDING',%s), ('east',2,'PENDING',%s),
            ('east',3,'PENDING',%s), ('east',4,'PAID',%s),
            ('east',5,'PENDING',%s), ('west',1,'PENDING',%s)""",
            tuple(T + ms for ms in ("500", "499", "498", "498", "999", "498")))
        now = T + "499"
        diff = execute(conn, """SELECT order_id,
            TIMESTAMPDIFF(SECOND, pay_deadline, %s),
            TIMESTAMPDIFF(MICROSECOND, pay_deadline, %s)
            FROM checkout_order WHERE tenant='east' ORDER BY order_id""", (now, now))
        equal(diff, ((1, 0, -1000), (2, 0, 0), (3, 0, 1000),
                     (4, 0, 1000), (5, 0, -500000)))

        conn.begin()
        try:
            equal(close(conn, 1, now, sql=BAD), 1)
            equal(close(conn, 5, now, sql=BAD), 1)
        finally:
            conn.rollback()
        equal(execute(conn, """SELECT order_id FROM checkout_order
             WHERE tenant='east' AND state='PENDING' AND pay_deadline<=%s
             ORDER BY pay_deadline,order_id""", (now,)), ((3,), (2,)))
        equal([close(conn, i, now) for i in (1, 2, 3, 4, 5)], [0, 1, 1, 0, 0])
        equal(close(conn, 2, now), 0)
        equal(close(conn, 1, T + "500"), 1)
        equal(execute(conn, """SELECT tenant,order_id,state FROM checkout_order
                         ORDER BY tenant,order_id"""),
            (("east", 1, "CLOSED"), ("east", 2, "CLOSED"), ("east", 3, "CLOSED"),
             ("east", 4, "PAID"), ("east", 5, "PENDING"), ("west", 1, "PENDING")))
        print("one ms early: SECOND diff=0, MICROSECOND=-1000; incorrect update=1, "
              "direct deadline=0; exact deadline=1; paid and other tenant unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
