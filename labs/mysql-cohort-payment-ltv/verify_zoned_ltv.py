"""Real isolated MySQL: 23/25-hour cohorts, UTC facts, overlap and source closure."""
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from business_days import bounds
from verify import interrupt, main

SQL = Path(__file__).with_name("zoned-day-ltv.sql").read_text()
WEST, EAST = "America/Los_Angeles", "Asia/Shanghai"
CAL = "test-v1"


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        assert cur.fetchone() == ("8.0.46",)
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE tz_fixture")
        cur.execute("USE tz_fixture")
        for ddl in (
            """CREATE TABLE day_bounds (
                calendar_id VARCHAR(24), zone_id VARCHAR(40), day DATE,
                start_utc DATETIME(3) NOT NULL, end_utc DATETIME(3) NOT NULL,
                PRIMARY KEY(calendar_id,zone_id,day), CHECK(start_utc < end_utc)
            ) ENGINE=InnoDB""",
            """CREATE TABLE zone_coverage (
                calendar_id VARCHAR(24), zone_id VARCHAR(40), day DATE,
                stream ENUM('mall','draw'), PRIMARY KEY(calendar_id,zone_id,day,stream)
            ) ENGINE=InnoDB""",
            """CREATE TABLE registrations (
                member_id INT PRIMARY KEY, registered_utc DATETIME(3) NOT NULL,
                KEY reg_time(registered_utc)
            ) ENGINE=InnoDB""",
            """CREATE TABLE captured_purchase (
                stream ENUM('mall','draw'), event_id INT, member_id INT NOT NULL,
                paid_utc DATETIME(3) NOT NULL, cent INT NOT NULL CHECK(cent>0),
                PRIMARY KEY(stream,event_id), KEY member_time(member_id,paid_utc)
            ) ENGINE=InnoDB""",
        ):
            cur.execute(ddl)

        def add_calendar(zone, day):
            cur.executemany("INSERT INTO day_bounds VALUES (%s,%s,%s,%s,%s)",
                [(CAL, zone, day + timedelta(days=i), *bounds(day + timedelta(days=i), zone))
                 for i in range(2)])
            cur.executemany("INSERT INTO zone_coverage VALUES (%s,%s,%s,%s)", [
                (CAL, zone, day + timedelta(days=i), stream)
                for i in range(2) for stream in ("mall", "draw")
            ])

        def query(day, *, zone=WEST, ver=CAL, as_of="2026-11-04 00:00:00"):
            cur.execute(SQL, dict(calendar=ver, zone=zone, cohort=day, as_of=as_of, max_day=1))
            return cur.fetchall()

        spring, fall = date(2026, 3, 8), date(2026, 11, 1)
        assert bounds(spring, WEST) == (datetime(2026,3,8,8), datetime(2026,3,9,7))
        assert bounds(fall, WEST) == (datetime(2026,11,1,7), datetime(2026,11,2,8))
        for zone, day in ((WEST, spring), (WEST, fall), (EAST, fall)):
            add_calendar(zone, day)
        cur.executemany("INSERT INTO registrations VALUES (%s,%s)", [
            (1, "2026-03-08 08:00:00.001"), (2,"2026-03-08 08:00:00.002"),
            (3, "2026-11-01 07:00:00.000"), (4,"2026-11-01 07:00:00.001"),
            (5, "2026-11-02 08:00:00.000"), # next-day signup not in the denominator
        ])
        cur.executemany("INSERT INTO captured_purchase VALUES (%s,%s,%s,%s,%s)", [
            ("mall",1,1,"2026-03-08 08:00:00.000",999), # pre-registration
            ("mall",2,1,"2026-03-09 06:59:59.999",200),
            ("draw",2,1,"2026-03-09 07:00:00.000",30),
            ("mall",3,3,"2026-11-01 08:30:00.000",100), # 01:30 PDT
            ("draw",3,3,"2026-11-01 09:30:00.000",40),  # 01:30 PST, a distinct receipt
            ("draw",4,3,"2026-11-02 07:59:59.999",60),  # 25th hour belongs to D0
            ("mall",4,3,"2026-11-02 08:00:00.000",100), # D1 exactly
            ("mall",5,3,"2026-11-03 08:00:00.000",999), # D2 exactly
        ])

        ready = lambda day_no, cents: (day_no, 2, "READY", cents, Decimal(cents)/2)
        pending = lambda day_no, count=2: (day_no, count, "PENDING", None, None)
        assert query(spring) == (ready(0,200), ready(1,230))
        assert query(fall) == (ready(0,200), ready(1,300))
        assert query(fall, as_of="2026-11-02 07:59:59.999") == (pending(0),pending(1))
        assert query(fall, as_of="2026-11-02 08:00:00.000") == (ready(0,200),pending(1))
        assert query(fall, ver="missing") == (pending(0,None),pending(1,None))

        # Shanghai differs: two LA D0 payments fall on Shanghai D0, the 25th hour does not.
        assert query(fall, zone=EAST) == (ready(0,140),ready(1,300))
        tomorrow = fall + timedelta(days=1)
        cur.execute("""DELETE FROM zone_coverage WHERE calendar_id=%s AND zone_id=%s
                       AND day=%s AND stream='draw'""", (CAL,WEST,tomorrow))
        assert query(fall) == (ready(0,200),pending(1))  # Shanghai closes don't count in LA
        cur.execute("INSERT INTO zone_coverage VALUES (%s,%s,%s,'draw')", (CAL,WEST,tomorrow))
        cur.execute("""UPDATE day_bounds SET start_utc=start_utc - INTERVAL 1 SECOND
                       WHERE calendar_id=%s AND zone_id=%s AND day=%s""", (CAL,WEST,tomorrow))
        assert query(fall) == (ready(0,200),pending(1))  # reject overlapping imported calendar
        # Same UTC facts, calendar and figures even on a non-UTC reporting connection.
        cur.execute("SET SESSION time_zone = '+08:00'")
        assert query(spring) == (ready(0,200), ready(1,230))
        print("Los Angeles: spring 23h D0=200 D1=230; fall 25h D0=200 D1=300; 2 registrants")
        print("repeated 01:30 both counted; Shanghai D0=140, no borrowed closure")
        print("unclosed day, absent calendar revision and overlap are PENDING")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to execute fixture assertions")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
