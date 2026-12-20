"""Real MySQL checks for a UTC+08 business day over epoch-second visit data."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
import signal
import sys

import pymysql
from verify import execute, interrupt, main

HERE = Path(__file__).resolve().parent
UTC8 = timezone(timedelta(hours=8))


def bounds(day):
    return tuple(int(datetime.combine(d, time(), UTC8).timestamp())
                 for d in (day, day + timedelta(days=1)))


def equal(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: {actual!r} != {expected!r}")
    print(f"{label}: {actual!r}")


def exercise(config, data):
    day = date(2026, 12, 21)
    start, end = bounds(day)
    with closing(pymysql.connect(**config)) as db:
        version, directory = execute(db, "SELECT VERSION(), @@datadir")[0]
        if version != "8.0.46" or Path(directory) != data:
            raise RuntimeError("not the pinned isolated MySQL")
        execute(db, "CREATE DATABASE visit_report")
        execute(db, "USE visit_report")
        execute(db, """
            CREATE TABLE visit (
                id BIGINT PRIMARY KEY, page VARCHAR(20) NOT NULL,
                visited_at BIGINT NOT NULL, member_id BIGINT NULL,
                KEY lookup_day(page, visited_at)
            ) ENGINE=InnoDB
        """)
        with db.cursor() as cur:
            cur.executemany("INSERT INTO visit VALUES (%s,%s,%s,%s)", [
                (1, "home", start - 1, 99),
                (2, "home", start, 11),
                (3, "home", start + 1, None),
                (4, "home", start + 2, 11),
                (5, "home", start + 43200, 12),
                (6, "home", end, 13),
                (7, "cart", start, 30),
            ])
        execute(db, "SET SESSION time_zone='+00:00'")
        equal("absent named zone rule returns NULL",
              execute(db, "SELECT CONVERT_TZ('2026-12-21 00:00:00','+00:00','Asia/Shanghai')"),
              ((None,),))
    report = (HERE / "report.sql").read_text()
    wrong = """
        SELECT COUNT(*), COUNT(DISTINCT member_id), COUNT(*) - COUNT(member_id) FROM visit
        WHERE page=%s AND DATE(FROM_UNIXTIME(visited_at))=%s
    """
    for offset, expected in [("+00:00", (2, 2, 0)), ("+09:00", (5, 3, 1))]:
        with closing(pymysql.connect(**dict(config, database="visit_report"))) as db:
            execute(db, "SET SESSION time_zone=%s", (offset,))
            equal(f"session {offset} old report", execute(db, wrong, ("home", day))[0], expected)
            equal(f"session {offset} bound report PV/UV/guest PV",
                  execute(db, report, ("home", start, end))[0], (4, 2, 1))
            lo, hi = bounds(day + timedelta(days=2))
            equal(f"session {offset} empty day test", execute(db, report, ("home", lo, hi))[0],
                  (0, 0, 0))
    print(f"MySQL {version} / business range [{start}, {end})")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
