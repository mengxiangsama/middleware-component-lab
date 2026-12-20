import signal
import sys
from pathlib import Path
import pymysql
from verify import execute, interrupt, main

SQL = Path(__file__).with_name("report.sql").read_text(encoding="utf-8")
START, END = "2026-12-19 16:00:00", "2026-12-20 16:00:00"


def equal(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")


def exercise(config, _data):
    with pymysql.connect(**dict(config, autocommit=True)) as conn:
        execute(conn, "CREATE DATABASE visits")
        execute(conn, "USE visits")
        execute(conn, """CREATE TABLE homepage_visit (
            tenant VARCHAR(12) NOT NULL, event_id INT NOT NULL,
            event_at DATETIME NOT NULL, channel_code VARCHAR(12),
            member_id INT, PRIMARY KEY(tenant,event_id)) ENGINE=InnoDB""")
        execute(conn, """INSERT INTO homepage_visit VALUES
            ('east',1,%s,'app',7), ('east',2,%s,'app',7), ('east',3,%s,'app',NULL),
            ('east',4,%s,'web',7), ('east',5,%s,'web',8),
            ('east',6,%s,NULL,8), ('east',7,%s,NULL,NULL),
            ('west',1,%s,'app',9), ('east',8,%s,'app',10)""",
                (START,) * 8 + (END,))
        rows = execute(conn, SQL, ("east", START, END))
        equal(rows, (
            (0, None, 2, 1, 1), (0, "app", 3, 1, 1), (0, "web", 2, 2, 0),
            (1, None, 7, 2, 2),
        ))
        details = rows[:-1]
        equal(sum(r[2] for r in details), 7)
        equal(sum(r[3] for r in details), 4)
        # Coalescing the raw NULL dimension cannot tell real unknown from rollup.
        equal([r[0] for r in rows if r[1] is None], [0, 1])
        equal(execute(conn, SQL, ("west", START, END)), (
            (0, "app", 1, 1, 0), (1, None, 1, 1, 0)
        ))
        equal(execute(conn, SQL, ("empty", START, END)), ())
        unknown_only = execute(conn, SQL.replace("AND event_at < %s",
            "AND event_at < %s AND channel_code IS NULL"), ("east", START, END))
        equal(unknown_only, ((0, None, 2, 1, 1), (1, None, 2, 1, 1)))
        print("unknown=2 PV / 1 UV / 1 guest; total=7 PV / 2 UV / 2 guest; "
              "summing per-channel UV incorrectly yields 4; filtered rollup covers only selection")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
