"""Real MySQL report: D0 gross versus as-of net for the same original cohort."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

SQL = Path(__file__).with_name("first-day-net.sql").read_text()
EARLY = "2026-12-02 02:00:00"
LATER = "2026-12-03 02:00:00"
BAD = "2026-12-04 02:00:00"


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("CREATE DATABASE ltv_net")
        conn.select_db("ltv_net")
        for sql in (
            "CREATE TABLE registrations (member_id INT PRIMARY KEY,registered_utc DATETIME(3) NOT NULL)",
            """CREATE TABLE captured_purchase (
                stream ENUM('mall','draw'), event_id INT, member_id INT NOT NULL,
                paid_utc DATETIME(3) NOT NULL, cent INT NOT NULL CHECK (cent>0),
                PRIMARY KEY(stream,event_id))""",
            "CREATE TABLE coverage (business_day DATE,stream ENUM('mall','draw'),PRIMARY KEY(business_day,stream))",
            """CREATE TABLE confirmed_refund (
                stream ENUM('mall','draw'), refund_id INT, original_event_id INT NOT NULL,
                confirmed_utc DATETIME(3) NOT NULL, known_utc DATETIME(3) NOT NULL,
                cent INT NOT NULL CHECK (cent>0),
                PRIMARY KEY(stream,refund_id),
                FOREIGN KEY(stream,original_event_id) REFERENCES captured_purchase(stream,event_id),
                CHECK(known_utc>=confirmed_utc))""",
            "CREATE TABLE refund_seal (cutoff_utc DATETIME(3),stream ENUM('mall','draw'),PRIMARY KEY(cutoff_utc,stream))",
        ):
            cur.execute(sql + " ENGINE=InnoDB")
        cur.execute("""INSERT INTO registrations VALUES
          (1,'2026-11-30 16:00:00'),(2,'2026-11-30 17:00:00'),(3,'2026-12-01 01:00:00')""")
        cur.execute("""INSERT INTO captured_purchase VALUES
          ('mall',7,1,'2026-12-01 01:00:00',100),
          ('draw',7,1,'2026-12-01 02:00:00',100),
          ('draw',8,1,'2026-12-01 16:00:00',900)""")
        cur.execute("INSERT INTO coverage VALUES ('2026-12-01','mall'),('2026-12-01','draw')")

        def report(cutoff):
            cur.execute(SQL, {"cohort_day": "2026-12-01", "as_of_utc": cutoff})
            return cur.fetchone()

        def seal(cutoff, *streams):
            cur.executemany("INSERT INTO refund_seal VALUES (%s,%s)", [(cutoff, s) for s in streams])

        # A source seal asserts intake completeness to the frozen cutoff, not that
        # an earlier day can never receive a newly known refund later.
        seal(EARLY, "mall", "draw")
        assert report(EARLY) == (3,200,"READY",200,Decimal("66.67"))
        cur.execute("""INSERT INTO confirmed_refund VALUES
          ('mall',10,7,'2026-12-02 04:00:00','2026-12-02 04:00:00',20),
          ('mall',11,7,'2026-12-02 05:00:00','2026-12-02 05:00:00',10),
          ('draw',10,7,'2026-12-02 06:00:00','2026-12-02 06:00:00',5),
          ('draw',12,8,'2026-12-02 07:00:00','2026-12-02 07:00:00',50),
          ('mall',12,7,'2026-12-02 01:00:00','2026-12-03 02:00:00',7)""")
        seal(LATER, "mall")
        assert report(LATER) == (3,200,"PENDING",None,None)
        seal(LATER, "draw")
        assert report(LATER) == (3,200,"READY",165,Decimal("55.00"))
        assert report(EARLY) == (3,200,"READY",200,Decimal("66.67"))
        print("D0 gross=200; same day-1 refunds on original D0 receipts make as-of net=165; 3 registrations, net LTV0=55.00")
        print("only one refund source sealed: net pending; D1 payment, later-known refund and foreign stream IDs do not mix")

        cur.execute("""INSERT INTO confirmed_refund VALUES
          ('mall',13,7,'2026-12-03 08:00:00','2026-12-03 08:00:00',80)""")
        seal(BAD, "mall", "draw")
        assert report(BAD) == (3,200,"CHECK_REFUND",None,None)
        assert report(LATER) == (3,200,"READY",165,Decimal("55.00"))
        print("over-refunded payment is flagged rather than clamped; older cutoff still net=165")
        cur.execute("SELECT VERSION()")
        print("MySQL", cur.fetchone()[0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
