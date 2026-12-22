from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

SQL = Path(__file__).with_name("ltv.sql").read_text()


def exercise(cfg, _data, *, docker_84=False):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        version = cur.fetchone()[0]
        if docker_84:
            assert version.startswith("8.4."), version
        else:
            assert version == "8.0.46", version
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE cohort_ltv_fixture")
        cur.execute("USE cohort_ltv_fixture")
        cur.execute("""CREATE TABLE registrations (
            member_id INT PRIMARY KEY, registered_utc DATETIME(3) NOT NULL) ENGINE=InnoDB""")
        cur.execute("""CREATE TABLE captured_purchase (
            stream ENUM('mall','draw') NOT NULL, event_id INT NOT NULL, member_id INT NOT NULL,
            paid_utc DATETIME(3) NOT NULL, cent INT NOT NULL CHECK (cent > 0),
            PRIMARY KEY (stream,event_id), KEY member_time (member_id,paid_utc)) ENGINE=InnoDB""")
        cur.execute("""CREATE TABLE coverage (
            business_day DATE NOT NULL, stream ENUM('mall','draw') NOT NULL,
            PRIMARY KEY (business_day,stream)) ENGINE=InnoDB""")
        # A=seven registered on Dec1, only one spends. B=one on Dec2.
        cur.executemany("INSERT INTO registrations VALUES (%s,%s)", [
            (i, "2026-11-30 16:00:00.100") for i in range(1,8)] +
            [(8, "2026-12-01 16:00:00.000"), (9,"2026-12-02 16:00:00.000")])
        cur.executemany("INSERT INTO captured_purchase VALUES (%s,%s,%s,%s,%s)", [
            ("mall", 1, 1, "2026-11-30 16:00:00.099", 999), # before registration
            ("mall", 2, 1, "2026-11-30 16:00:00.100", 4),   # equal to registration
            ("draw", 2, 1, "2026-12-01 02:30:00.000", 4),   # same numeric ID, distinct source
            ("mall", 3, 1, "2026-12-01 15:59:59.999", 1),   # 1ms before next business day
            ("draw", 3, 1, "2026-12-01 16:00:00.000", 198), # next day exact boundary
            ("mall", 4, 1, "2026-12-02 16:00:00.000", 888), # outside D0–D1
            ("draw", 4, 8, "2026-12-01 16:00:00.001", 20),
        ])
        cur.execute("""INSERT INTO coverage VALUES
           ('2026-12-01','mall'),('2026-12-01','draw'),
           ('2026-12-02','mall'),('2026-12-02','draw'),
           ('2026-12-03','mall'),('2026-12-04','mall'),('2026-12-04','draw')""")

        def report(today="2026-12-05", *, same_cohorts=False, horizon=1):
            cur.execute(SQL, {"first_registration":"2026-12-01", "last_registration_excl":"2026-12-04",
                              "current_business_day":today, "max_day_no":horizon, "same_cohorts":same_cohorts})
            return {(scope, day, idx): tuple(fields) for scope, day, idx, *fields in cur.fetchall()}

        a, b, c = (date(2026,12,d) for d in (1,2,3))
        result = report()
        assert result["COHORT",a,0] == (7,7,9,9,Decimal("1.29")), result
        assert result["COHORT",a,1] == (7,7,None,207,Decimal("29.57")), result
        assert result["COHORT",b,1] == (1,0,None,None,None), result
        assert result["COHORT",c,0] == (1,0,None,None,None), result
        assert result["COHORT",c,1] == (1,0,None,None,None), result
        assert result["TOTAL",None,0] == (9,8,29,29,Decimal("3.63")), result
        assert result["TOTAL",None,1] == (9,7,None,207,Decimal("29.57")), result

        cur.execute("INSERT INTO coverage VALUES ('2026-12-03','draw')")
        revised = report()
        assert revised["COHORT",c,0] == (1,1,0,0,Decimal("0.00")), revised
        assert revised["COHORT",b,1] == (1,1,None,20,Decimal("20.00")), revised
        assert revised["TOTAL",None,1] == (9,9,None,227,Decimal("25.22")), revised
        assert report("2026-12-03")["COHORT",b,1] == (1,0,None,None,None)
        # Large first-day spend from an immature cohort can make an aggregate gross LTV fall
        # if every column uses a different population. The underlying cohorts did not fall.
        cur.execute("INSERT INTO captured_purchase VALUES ('mall',5,9,'2026-12-02 16:00:00.001',1000)")
        cur.execute("DELETE FROM coverage WHERE business_day='2026-12-04' AND stream='draw'")
        dynamic = report()
        common = report(same_cohorts=True)
        assert dynamic["TOTAL",None,0] == (9,9,1029,1029,Decimal("114.33")), dynamic
        assert dynamic["TOTAL",None,1] == (9,8,None,227,Decimal("28.38")), dynamic
        assert common["TOTAL",None,0] == (9,8,29,29,Decimal("3.63")), common
        assert common["TOTAL",None,1] == (9,8,None,227,Decimal("28.38")), common
        for key in dynamic:
            if key[0] == "COHORT":
                assert dynamic[key] == common[key], key
        assert common["COHORT",c,0] == (1,1,1000,1000,Decimal("1000.00"))
        assert common["COHORT",c,1] == (1,0,None,None,None)
        # D2 is incomplete for all cohorts, so a comparable curve must not insert fake zeros.
        no_eligible = report(today="2026-12-03", same_cohorts=True, horizon=2)
        for day_no in range(3):
            assert no_eligible["TOTAL",None,day_no] == (9,0,None,None,None), no_eligible
        assert report(same_cohorts=True, horizon=0) == report(horizon=0)
        print("changing eligible cohorts: 9 people D0=114.33 -> 8 people D1=28.38")
        print("fixed eligible cohorts: 8 people D0=3.63 -> D1=28.38, "
              "immature cohort detail D0=1000.00; no common cohorts -> NULL, not zero")

        print("Dec1: 7 members, 9 cents D0, 1.29 D0/person, 207 cumulative D1, 29.57 D1/person")
        print("D1: incomplete Dec3 -> 207/7=29.57; after both streams complete -> 227/9=25.22; a complete empty cohort is zero")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
