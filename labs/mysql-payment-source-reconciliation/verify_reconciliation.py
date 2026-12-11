from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute, interrupt, main


LAB = Path(__file__).resolve().parent
BOUNDARY = datetime.fromisoformat("2026-11-30 16:00:00.000")
CUTOFF = "2026-12-03 00:00:00.000"
AFTER = "2026-12-03 00:00:00.001"


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db:
        assert execute(db, "SELECT VERSION(),@@bind_address") == (("8.0.46", "127.0.0.1"),)
        assert execute(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        execute(db, "CREATE DATABASE payment_reconciliation_lab")
        execute(db, "USE payment_reconciliation_lab")
        for sql in filter(str.strip, (LAB / "schema.sql").read_text().split(";")):
            execute(db, sql)

        def claim(source, local, member, value, time, identity=None, *, status="SUCCESS"):
            arrival = "2026-12-02 00:00:00.000"
            execute(db, "INSERT INTO source_payment VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (source, local, member, value, time, arrival, status))
            if identity:
                execute(db, "INSERT INTO verified_identity VALUES (%s,%s,%s,%s,%s,%s)",
                        (source, local, "A", *identity, arrival))

        early = BOUNDARY - timedelta(milliseconds=1)
        actual = BOUNDARY + timedelta(milliseconds=1)
        # Four records represent three confirmed 700-cent payments. Local ref 42
        # and provider ref P1 each recur with a different namespace.
        claim("mall", "42", 1, 700, actual, ("M1", "P1"))
        claim("cashier", "dup", 1, 700, actual, ("M1", "P1"))
        claim("mall", "43", 1, 700, actual, ("M1", "P2"))
        claim("cashier", "42", 2, 700, actual, ("M2", "P1"))
        claim("mall", "prev", 1, 110, early, ("M1", "PREV"))
        claim("cashier", "missing-map", 4, 300, BOUNDARY)
        claim("mall", "conflict", 3, 900, actual, ("M1", "BAD_AMOUNT"))
        claim("cashier", "conflict", 3, 1000, actual, ("M1", "BAD_AMOUNT"))
        claim("mall", "date-mismatch", 3, 200, actual, ("M1", "BAD_DATE"))
        claim("cashier", "date-mismatch", 3, 200, early, ("M1", "BAD_DATE"))
        claim("mall", "member-mismatch", 3, 500, actual, ("M1", "BAD_MEMBER"))
        claim("cashier", "member-mismatch", 5, 500, actual, ("M1", "BAD_MEMBER"))
        claim("mall", "missing-time", 6, 600, None, ("M1", "NO_TIME"))
        claim("cashier", "other-time", 6, 600, actual, ("M1", "NO_TIME"))
        claim("mall", "unpaid", 7, 800, None, ("M1", "NEVER"), status="PENDING")
        claim("cashier", "canceled", 8, 800, None, ("M1", "CANCELED"), status="CLOSED")

        query = (LAB / "reconcile.sql").read_text()

        def reconcile(cutoff, field_filter=""):
            if field_filter:
                modified = query.replace("AND p.seen_at_utc < %(cutoff)s",
                                         "AND p.seen_at_utc < %(cutoff)s " + field_filter)
            else:
                modified = query
            return execute(db, modified, {"cutoff": cutoff, "start": BOUNDARY,
                                            "end": BOUNDARY + timedelta(days=1)})

        def into_day(rows):
            return {(r[2], r[3]): (r[7], r[8]) for r in rows
                    if r[0] == "CONFIRMED" and BOUNDARY <= r[9] < BOUNDARY + timedelta(days=1)}

        report = (LAB / "daily.sql").read_text().replace("/* reconciliation-query */", query)
        def daily(cutoff, start=BOUNDARY, end=BOUNDARY + timedelta(days=1)):
            return execute(db, report, {"cutoff": cutoff, "start": start, "end": end})[0]

        old = reconcile(CUTOFF)
        assert daily(CUTOFF) == (2100, 3, 2, 1, 3, 1)
        assert daily(CUTOFF, BOUNDARY-timedelta(days=1), BOUNDARY) == (110, 1, 1, 1, 3, 1)
        assert Counter(r[0] for r in old) == {
            "CONFIRMED": 4, "CONFLICT": 3, "MISSING_PAID_TIME": 1, "UNMAPPED": 1,
        }
        assert into_day(old) == {("M1", "P1"): (1, 700), ("M1", "P2"): (1, 700),
                                 ("M2", "P1"): (2, 700)}
        assert next(r for r in old if r[3] == "PREV")[9] == early
        assert next(r for r in old if r[3] == "P1" and r[2] == "M1")[6] == 2
        assert next(r for r in old if r[0] == "UNMAPPED")[4:6] == ("cashier", "missing-map")

        # On the four known duplicate/equal-value observations alone, common
        # combining strategies still fail, even before unresolved rows.
        assert execute(db, """
            SELECT SUM(amount_minor),SUM(DISTINCT amount_minor)
            FROM source_payment
            WHERE (source_name,local_ref) IN
              (('mall','42'),('cashier','dup'),('mall','43'),('cashier','42'))
        """) == ((2800, 700),)
        print("three mapped 700-cent payments -> 2100; raw union says 2800, SUM(DISTINCT amount) says 700")

        prefiltered = reconcile(CUTOFF, "AND p.paid_at_utc >= %(start)s AND p.paid_at_utc < %(end)s")
        assert into_day(prefiltered)[("M1", "BAD_DATE")] == (3, 200)
        assert into_day(prefiltered)[("M1", "NO_TIME")] == (6, 600)
        assert not any(r[0] == "CONFIRMED" and r[3] in ("BAD_DATE", "NO_TIME") for r in old)
        print("group before date filter: wrong partial groups count 200 + 600; true missing, amount, time and member conflicts withheld")

        execute(db, "INSERT INTO verified_identity VALUES ('cashier','missing-map','A','M1','LATE',%s)",
                (CUTOFF,))
        assert reconcile(CUTOFF) == old
        assert daily(CUTOFF) == (2100, 3, 2, 1, 3, 1)
        assert daily(AFTER) == (2400, 4, 3, 0, 3, 1)
        new = reconcile(AFTER)
        assert into_day(new)[("M1", "LATE")] == (4, 300)
        assert sum(value for _, value in into_day(new).values()) == 2400
        assert not any(r[0] == "UNMAPPED" for r in new)
        print("new mapping exactly at cutoff: old replay remains 2100 + unresolved; new cutoff yields 2400, conflicts still unresolved")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
