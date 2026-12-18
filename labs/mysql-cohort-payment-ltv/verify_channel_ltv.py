"""Check stable report scope and coverage with real MySQL."""
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

SQL = Path(__file__).with_name("channel-ltv.sql").read_text()


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION(), @@SESSION.sql_mode")
        version, mode = cur.fetchone()
        assert version == "8.0.46" and "ONLY_FULL_GROUP_BY" in mode.split(",")
        cur.execute("CREATE DATABASE channel_fixture")
        cur.execute("USE channel_fixture")
        for statement in (
            "CREATE TABLE calendar_day(day DATE PRIMARY KEY)",
            "CREATE TABLE signup_closed(day DATE PRIMARY KEY)",
            "CREATE TABLE payment_closed(day DATE PRIMARY KEY)",
            "CREATE TABLE report_scope(scope_id VARCHAR(24) PRIMARY KEY, channel_code VARCHAR(20))",
            "CREATE TABLE signup(member_id INT PRIMARY KEY, signup_day DATE NOT NULL, channel VARCHAR(20))",
            "CREATE TABLE valid_payment(payment_id INT PRIMARY KEY, member_id INT NOT NULL,"
            " day DATE NOT NULL, cents INT NOT NULL, KEY(member_id,day))",
        ):
            cur.execute(statement)
        days = [date(2026,12,d) for d in range(1,7)]
        cur.executemany("INSERT INTO calendar_day VALUES (%s)", [(d,) for d in days])
        cur.executemany("INSERT INTO signup_closed VALUES (%s)", [(d,) for d in days[:4]])
        cur.executemany("INSERT INTO payment_closed VALUES (%s)", [(d,) for d in days[:3]])
        cur.execute("INSERT INTO report_scope VALUES ('ALL',NULL),('UNATTRIBUTED',NULL),('APP','APP'),('WEB','WEB')")
        cur.executemany("INSERT INTO signup VALUES (%s,%s,%s)", [
            (1,days[0],"APP"), (2,days[0],"APP"), (3,days[0],None),
            (4,days[1],"WEB"), (5,days[3],"APP"), (6,days[4],"APP"),
        ])
        cur.executemany("INSERT INTO valid_payment VALUES (%s,%s,%s,%s)", [
            (1,1,days[0],900), (2,1,days[1],100), (3,3,days[0],400),
            (4,5,days[3],100), (5,1,days[2],200),
        ])

        cur.execute("""SELECT c.day,s.channel,COUNT(s.member_id)
                    FROM calendar_day c LEFT JOIN signup s ON s.signup_day=c.day AND s.channel='APP'
                    WHERE c.day=%s GROUP BY c.day,s.channel""", (days[1],))
        assert cur.fetchone() == (days[1],None,0)

        def report(scope):
            cur.execute(SQL, {"scope":scope, "start":days[0], "end":days[5]})
            rows = cur.fetchall()
            assert len(rows) == 60 and {r[0] for r in rows} == {scope}
            return {(d,n): state for _,d,n,*state in rows}

        app = report("APP")
        assert app[days[0],1] == [2,"READY",900,Decimal("4.50")]
        assert app[days[0],2] == [2,"READY",1000,Decimal("5.00")]
        assert app[days[0],3] == [2,"READY",1200,Decimal("6.00")]
        assert app[days[0],4] == [2,"PAY_PENDING",None,None]
        assert app[days[1],1] == app[days[2],1] == [0,"NO_SIGNUPS",0,None]
        assert app[days[3],1] == [1,"PAY_PENDING",None,None]
        assert app[days[4],1] == [None,"REG_PENDING",None,None]
        assert report("WEB")[days[1],2] == [1,"READY",0,Decimal("0.00")]
        assert report("UNATTRIBUTED")[days[0],1] == [1,"READY",400,Decimal("4.00")]
        assert report("ALL")[days[0],1] == [3,"READY",1300,Decimal("4.33")]
        cur.execute("INSERT INTO payment_closed VALUES (%s)", (days[3],))
        assert report("APP")[days[3],1] == [1,"READY",100,Decimal("1.00")]
        assert report("APP")[days[3],2] == [1,"PAY_PENDING",None,None]
        print("APP zero-signup dates preserved; WEB true zero, unattributed and ALL separate")
        print("APP D0 / first two days: 900 / 1000 cents, denominators both 2")
        print("incomplete registration hides user count; incomplete payment hides money")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to execute fixture assertions")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
