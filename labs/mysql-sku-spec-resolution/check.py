"""Exact SKU resolution is not a stock-filtered compatibility lookup."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from selection import check_for_add, find

HERE = Path(__file__).resolve().parent
COLOR = "8000000000000000000"
SIZE = "11"
WHITE, GRAY, S45, S46 = "10", "12", "21", "22"
FULL = [[COLOR, WHITE], [SIZE, S45]]


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION()")
        print("MySQL", cur.fetchone()[0])
        cur.execute("CREATE DATABASE sku_selection")
        cur.execute("USE sku_selection")
        for ddl in (HERE / "schema.sql").read_text().split(";"):
            if ddl.strip():
                cur.execute(ddl)
        cur.executemany("INSERT INTO product VALUES (%s, %s, 1)", [(7, 101), (7, 102), (7, 103), (7, 104), (8, 101)])
        for row in [(7,101,COLOR),(7,101,SIZE),(7,102,COLOR),(7,104,COLOR),(8,101,COLOR)]:
            cur.execute("INSERT INTO axis VALUES (%s,%s,%s)", row)
        cur.executemany("INSERT INTO allowed_value VALUES (%s,%s,%s,%s)",
                        [(7,101,COLOR,WHITE),(7,101,SIZE,S45),(7,101,SIZE,S46),
                         (7,102,COLOR,GRAY),(7,104,COLOR,GRAY),(8,101,COLOR,GRAY)])
        cur.executemany("INSERT INTO sku VALUES (%s,%s,%s,%s,%s)",
                        [(7,101,501,1,4),(7,101,502,1,0),(7,102,601,1,1),
                         (7,103,701,1,1),(7,104,801,1,1),(8,101,501,1,8)])
        cur.executemany("INSERT INTO sku_value VALUES (%s,%s,%s,%s,%s)",
                        [(7,101,501,COLOR,WHITE),(7,101,501,SIZE,S45),
                         (7,101,502,COLOR,WHITE),(7,101,502,SIZE,S46),(7,102,601,COLOR,GRAY),
                         (8,101,501,COLOR,GRAY)])
        white = [[COLOR,WHITE]]
        assert find(cur, 7, 101, white, exact=False) == ((501,4),(502,0))
        cur.execute("""SELECT v.sku_id FROM sku_value AS v JOIN sku AS s USING(tenant,product_id,sku_id)
                       WHERE v.tenant=7 AND v.product_id=101 AND v.value_id=10 AND s.stock>0
                       GROUP BY v.sku_id HAVING COUNT(DISTINCT v.value_id)=1""")
        assert cur.fetchall() == ((501,),)
        assert find(cur, 7, 101, white, exact=True) == ()
        assert find(cur, 7, 101, FULL[::-1], exact=True) == ((501,4),)
        for invalid in [[], FULL + [[SIZE,S46]], FULL + [[SIZE,S45]], [[COLOR,GRAY]], [[SIZE,WHITE]]]:
            assert find(cur, 7, 101, invalid, exact=True) == ()
        assert find(cur, 7, 102, [[COLOR,GRAY]], exact=True) == ((601,1),)
        assert find(cur, 7, 103, [], exact=True) == ((701,1),)
        assert find(cur, 7, 104, [], exact=True) == ()  # broken SKU with required axis
        assert find(cur, 8, 101, [[COLOR,GRAY]], exact=True) == ((501,8),)
        for invalid in (None, {}, [[float(COLOR), WHITE]], [["18446744073709551616", WHITE]]):
            try:
                find(cur, 7, 103, invalid, exact=True)
            except ValueError:
                pass
            else:
                raise AssertionError("malformed/omitted selection accepted")
        print("one in-stock compatible SKU does not resolve; reordered full choice and explicit zero-axis work")

        cur.execute("INSERT INTO sku VALUES (7,101,503,1,0)")
        cur.executemany("INSERT INTO sku_value VALUES (7,101,503,%s,%s)", FULL)
        with closing(pymysql.connect(**cfg)) as check, check.cursor() as c:
            c.execute("USE sku_selection")
            check.autocommit(False)
            assert check_for_add(c, 7, 101, 1, FULL) == "offer_required"
            assert check_for_add(c, 7, 101, 1, FULL, 501) == ("eligible", 501, 4)
            assert check_for_add(c, 7, 101, 1, FULL, 503) == "not_sellable"
            assert check_for_add(c, 7, 101, 1, FULL, 502) == "no_exact_match"
            check.commit()
            cur.execute("UPDATE product SET revision=2 WHERE tenant=7 AND product_id=101")
            assert check_for_add(c, 7, 101, 1, FULL, 501) == "refresh"
            check.commit()
            cur.execute("UPDATE sku SET listed=0 WHERE tenant=7 AND product_id=101 AND sku_id=501")
            assert check_for_add(c, 7, 101, 2, FULL, 501) == "no_exact_match"
            check.rollback()
        print("two exact offers need explicit identity; stale revision, unavailable stock and delisting rejected")


if __name__ == "__main__":
    from verify import interrupt, main

    if not __debug__:
        raise RuntimeError("Assertions are required")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
