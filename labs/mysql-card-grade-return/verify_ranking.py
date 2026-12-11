from contextlib import closing
from decimal import Decimal as D
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

LAB = Path(__file__).resolve().parent


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        assert cur.fetchone() == ("8.0.46",)
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE card_return_fixture")
        cur.execute("USE card_return_fixture")
        for statement in (LAB / "fixture.sql").read_text().split(";"):
            if statement.strip():
                cur.execute(statement)

        start, end = "2026-12-02 00:00:00", "2026-12-03 00:00:00"
        sql = (LAB / "ranking.sql").read_text()

        def report(band=None):
            cur.execute(sql, dict(start=start, end=end, market="CN", currency="CNY", mid_min=500, high_min=1000, band=band))
            return cur.fetchall()

        expected = (
            (1,"PSA:10",12,"current-10",11,D("900"),D("1000"),D("11.11"),"HIGH"),
            (1,"PSA:9",14,"current-9",10,D("450"),D("500"),D("11.11"),"MID"),
            (2,"PSA:9",21,"crossing-current",20,D("499.99"),D("500"),D("0.00"),"MID"),
            (3,"BGS:9",22,"new-grade",None,None,D("499.99"),None,"LOW"),
        )
        observed = report()
        assert observed == expected, observed
        low, mid, high = (report(band) for band in ("LOW", "MID", "HIGH"))
        assert low == expected[3:] and mid == expected[1:3] and high == expected[:1], (low, mid, high)
        assert len(set((*low, *mid, *high))) == len(low) + len(mid) + len(high) == len(observed)
        # Deliberately broken control: hold filters and ordering, remove grade from the identity.
        mixed_sql = sql.replace("PARTITION BY card_id, grade_key,", "PARTITION BY card_id,")
        mixed_sql = mixed_sql.replace("AND prior.grade_key = cur.grade_key AND prior.phase",
                                      "AND prior.phase")
        cur.execute(mixed_sql, dict(start=start, end=end, market="CN", currency="CNY", mid_min=500, high_min=1000, band=None))
        mixed = {row[0]: row for row in cur.fetchall()}
        assert mixed[1][4:8] == (11,D("900"),D("500"),D("-44.44")), mixed
        # A second broken control: filtering the sales first loses the out-of-band baseline.
        early_band_sql = sql.replace("AND sale_utc < %(end)s",
                                     "AND sale_utc < %(end)s AND price >= %(mid_min)s AND price < %(high_min)s")
        cur.execute(early_band_sql, dict(start=start, end=end, market="CN", currency="CNY",
                                        mid_min=500, high_min=1000, band="MID"))
        early = {row[0]: row for row in cur.fetchall()}
        assert early[2][4:8] == (None,None,D("500"),None), early
        assert report("MID")[1][4] == 20
        print("card #1, no grade key: 900 -> 500, -44.44%; same grade: 450 -> 500 and 900 -> 1000, both +11.11%")
        print("500 only MID and retains 499.99 baseline; 1000 only HIGH; no same-grader baseline yields NULL")
        print("ties by sale ID; exact end, unknown grade, other market/currency, cancelled or invalid price excluded")


if __name__ == "__main__":
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
