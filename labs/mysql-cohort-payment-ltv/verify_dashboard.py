"""One-based elapsed *business dates* on a dashboard over a zero-based SQL contract."""
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main
from verify_ltv import SQL

WINDOWS = (*range(1, 8), 14, 30, 60, 90, 120)
COHORT = date(2026, 11, 25)


def dashboard_cells(rows):
    """Return paired total/per-person cells; preserve SQL NULL as pending."""
    by_offset = {(scope, day, offset): (total, per_person)
                 for scope, day, offset, _, _, _, total, per_person in rows}
    return {n: by_offset["COHORT", COHORT, n - 1] for n in WINDOWS}


def midnight_utc(offset):
    return datetime.combine(COHORT + timedelta(days=offset), datetime.min.time()) - timedelta(hours=8)


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        assert cur.fetchone() == ("8.0.46",)
        cur.execute("CREATE DATABASE dashboard_ltv_fixture")
        cur.execute("USE dashboard_ltv_fixture")
        cur.execute("""CREATE TABLE registrations (
            member_id INT PRIMARY KEY, registered_utc DATETIME(3) NOT NULL) ENGINE=InnoDB""")
        cur.execute("""CREATE TABLE captured_purchase (
            stream ENUM('mall','draw') NOT NULL, event_id INT NOT NULL, member_id INT NOT NULL,
            paid_utc DATETIME(3) NOT NULL, cent INT NOT NULL CHECK (cent > 0),
            PRIMARY KEY (stream,event_id), KEY member_time (member_id,paid_utc)) ENGINE=InnoDB""")
        cur.execute("""CREATE TABLE coverage (
            business_day DATE NOT NULL, stream ENUM('mall','draw') NOT NULL,
            PRIMARY KEY (business_day,stream)) ENGINE=InnoDB""")
        registered = midnight_utc(0) + timedelta(hours=8)
        cur.executemany("INSERT INTO registrations VALUES (%s,%s)",
                        [(1,registered),(2,registered),(3,midnight_utc(-1))])
        # 14-day threshold crosses a month. Values on each side intentionally differ.
        points = [(0,9),(1,20),(13,100),(14,200),(29,300),(30,400),
                  (59,500),(60,600),(89,700),(90,800),(119,900),(120,1000)]
        collected = []
        for i, (offset, cents) in enumerate(points, 1):
            if offset == 0:
                paid = registered
            elif offset in (13,29,59,89,119):
                paid = midnight_utc(offset + 1) - timedelta(milliseconds=1)
            else:
                paid = midnight_utc(offset)
            collected.append(("mall" if i % 2 else "draw", i, 1, paid, cents))
        collected += [("mall",501,3,midnight_utc(1),9000),
                      ("mall",502,1,registered-timedelta(milliseconds=1),8000)]
        cur.executemany("INSERT INTO captured_purchase VALUES (%s,%s,%s,%s,%s)", collected)
        cur.executemany("INSERT INTO coverage VALUES (%s,%s)",
                        [(COHORT+timedelta(days=d),stream) for d in range(121)
                         for stream in ("mall","draw") if (d,stream) != (13,"draw")])

        def query(today):
            cur.execute(SQL, dict(first_registration=COHORT,
                                  last_registration_excl=COHORT+timedelta(days=1),
                                  current_business_day=COHORT+timedelta(days=today),
                                  max_day_no=max(WINDOWS), same_cohorts=False))
            return cur.fetchall()

        incomplete = dashboard_cells(query(15))
        assert incomplete[14] == (None,None) and incomplete[2] == (29,Decimal("14.50"))
        cur.execute("INSERT INTO coverage VALUES (%s,'draw')",(COHORT+timedelta(days=13),))
        assert dashboard_cells(query(13))[14] == (None,None)
        partial = dashboard_cells(query(14))
        assert partial[14] == (129,Decimal("64.50"))
        full_rows = query(121)
        full = dashboard_cells(full_rows)
        for n in WINDOWS:
            total = sum(cent for day_no, cent in points if day_no < n)
            assert full[n] == (total,Decimal(total)/2), (n,full[n])
        last = {offset:(registered,observed,total)
                for scope, _, offset, registered, observed, _, total, _ in full_rows
                if scope == "COHORT"}
        assert last[13] == (2,2,129)
        assert last[14] == (2,2,329)
        assert last[120] == (2,2,5529)
        print("First 14 dates D0..D13 = 129 cents / 2; inclusive through D14 = 329")
        print("All 1–7/14/30/60/90/120 paired cells match; prior-day member and pre-registration payment excluded")
        print("Missing D13 source or still-open D13 -> NULL; D14 need not be covered for first 14 dates")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
