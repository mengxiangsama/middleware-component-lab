"""Verify gross and net cumulative series against an isolated MySQL database."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main
from verify_net import create_tables

SQL = Path(__file__).with_name("cumulative-net.sql").read_text()
EARLY = "2026-12-04 00:00:00"
LATE = "2026-12-05 00:00:00"
BAD = "2026-12-06 00:00:00"


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("CREATE DATABASE ltv_cumulative")
        conn.select_db("ltv_cumulative")
        create_tables(cur)
        cur.executemany("INSERT INTO registrations VALUES (%s,%s)", [
            (1, "2026-11-30 16:00:00"), (2, "2026-12-01 15:59:59.999"),
            (3, "2026-12-01 16:00:00"),
        ])
        cur.executemany("INSERT INTO captured_purchase VALUES (%s,%s,%s,%s,%s)", [
            ("mall", 7, 1, "2026-12-01 15:59:59.999", 100),
            ("draw", 7, 1, "2026-12-01 16:00:00", 200),
            ("mall", 8, 2, "2026-12-02 16:00:00", 500),
            ("draw", 9, 2, "2026-12-03 16:00:00", 900),  # D3 outside window.
            ("mall", 10, 3, "2026-12-02 00:00:00", 800),  # Other cohort.
            ("draw", 11, 2, "2026-12-01 15:59:59.998", 700),  # Before registration.
        ])
        cur.executemany("INSERT INTO coverage VALUES (%s,%s)", [
            (day, stream) for day in ("2026-12-01", "2026-12-02", "2026-12-03")
            for stream in ("mall", "draw") if (day, stream) != ("2026-12-02", "draw")
        ])

        def report(cutoff, day="2026-12-01", last=2):
            if not 0 <= last <= 90:
                raise ValueError("last day must be 0 through 90")
            cur.execute(SQL, {"cohort_day": day, "as_of_utc": cutoff, "last_day": last})
            return cur.fetchall()

        def seal(cutoff, *streams):
            cur.executemany("INSERT INTO refund_seal VALUES (%s,%s)", [(cutoff, s) for s in streams])

        def row(day, gross, net):
            return day, 2, gross, "READY", net, Decimal(net) / 2

        seal(EARLY, "mall", "draw")
        assert report(EARLY) == (row(0,100,100), (1,2,None,"PENDING",None,None),
                                 (2,2,None,"PENDING",None,None))
        cur.execute("INSERT INTO coverage VALUES ('2026-12-02','draw')")
        early = (row(0,100,100), row(1,300,300), row(2,800,800))
        assert report(EARLY) == early
        print("PASS missing draw D1 blocks D1/D2 despite D2 coverage; sealed prefix gross=100,300,800")
        cur.executemany("INSERT INTO confirmed_refund VALUES (%s,%s,%s,%s,%s,%s)", [
            ("mall", 1, 7, "2026-12-03 18:00:00", "2026-12-04 01:00:00", 30),
            ("mall", 2, 7, "2026-12-03 19:00:00", "2026-12-04 02:00:00", 10),
            ("draw", 1, 7, "2026-12-04 03:00:00", "2026-12-04 03:00:00", 50),
            ("mall", 3, 8, "2026-12-04 04:00:00", "2026-12-05 00:00:00", 60),
        ])
        seal(LATE, "draw")
        assert report(LATE) == tuple((i,2,g,"PENDING",None,None)
                                     for i,g in enumerate((100,300,800)))
        seal(LATE, "mall")
        late = (row(0,100,60), row(1,300,210), row(2,800,710))
        assert report(LATE) == late and report(EARLY) == early
        print("PASS late-known refunds follow original payment: net=60,210,710; LTV=30,105,355")
        print("PASS after capture coverage seals the older refund cutoff is unchanged; one refund seal keeps net pending")
        cur.execute("INSERT INTO confirmed_refund VALUES ('draw',2,7,'2026-12-05 01:00:00','2026-12-05 01:00:00',151)")
        seal(BAD, "mall", "draw")
        assert report(BAD) == (row(0,100,60), (1,2,300,"CHECK_REFUND",None,None),
                               (2,2,800,"CHECK_REFUND",None,None))
        assert report(LATE) == late
        print("PASS D1 over-refund blocks D1/D2 net, preserves D0 and gross")
        # Even covered payment dates must have actually ended at the requested cutoff.
        partial = "2026-12-02 00:00:00"
        seal(partial, "mall", "draw")
        assert report(partial) == (row(0,100,100), (1,2,None,"PENDING",None,None),
                                   (2,2,None,"PENDING",None,None))
        print("PASS an open calendar day stays pending despite a coverage marker")
        cur.execute("SELECT VERSION()")
        print("MySQL", cur.fetchone()[0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
