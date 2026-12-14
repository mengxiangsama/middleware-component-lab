"""MySQL read-side contract: an intentional zero is priced, not missing."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main
from verify_price import LIVE, ddl


# Only eligible SKU rows participate; the join preserves an SPU with no SKU or no published price.
VIEW = """
CREATE VIEW catalog_price AS
SELECT p.id, MIN(s.mall_price) AS price
FROM spu p LEFT JOIN sku s ON s.spu_id=p.id AND s.mall_status=TRUE
                             AND s.price_state='PUBLISHED'
GROUP BY p.id
"""
ORDER = " ORDER BY price IS NULL, price, id LIMIT %s"


def page(sql, last=None, size=2):
    if last is None:
        clause, args = "", ()
    else:
        last_id, last_price = last
        if last_price is None:
            clause, args = " WHERE price IS NULL AND id > %s", (last_id,)
        else:
            clause = " WHERE price IS NULL OR price > %s OR (price = %s AND id > %s)"
            args = (last_price, last_price, last_id)
    sql.execute("SELECT id,price FROM catalog_price" + clause + ORDER, (*args, size))
    return sql.fetchall()


def ids(rows):
    return tuple(id_ for id_, _ in rows)


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as sql:
        sql.execute("SELECT VERSION()")
        assert sql.fetchone()[0] == "8.0.46"
        sql.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert sql.fetchone()[1]
        sql.execute("CREATE DATABASE price_lab")
        sql.execute("USE price_lab")
        ddl(sql, "schema.sql")
        ddl(sql, "migrate.sql")
        sql.execute("INSERT INTO spu VALUES (4),(5),(6)")
        sql.execute("INSERT INTO sku(id,spu_id,gift_price) VALUES (401,4,90),(501,5,99),(601,6,50)")
        for args in ((1, "19.99", True, 102, 0), (1, "3.50", False, 103, 0),
                     (2, "0.00", True, 201, 0), (2, "25.99", True, 202, 0),
                     (4, "19.99", True, 401, 0)):
            assert sql.execute(LIVE, args) == 1
        sql.execute(VIEW)
        zero, nineteen = Decimal("0.00"), Decimal("19.99")
        sql.execute("SELECT id FROM catalog_price ORDER BY price,id LIMIT 2")
        assert sql.fetchall() == ((3,), (5,)), "ascending default should put NULL first"
        sql.execute("SELECT id,COALESCE(price,0) FROM catalog_price ORDER BY COALESCE(price,0),id LIMIT 2")
        assert sql.fetchall() == ((2, zero), (3, zero)), "COALESCE erases the distinction"
        start = page(sql)
        assert start == ((2, zero), (1, nineteen))
        # An ordinary tuple compare cannot get from equal-priced items into the NULL section.
        sql.execute("SELECT id FROM catalog_price WHERE (price,id)>(%s,%s) ORDER BY price,id",
                    (nineteen, 4))
        assert sql.fetchall() == ()
        mid = page(sql, start[-1])
        assert mid == ((4, nineteen), (3, None))
        end = page(sql, mid[-1])
        assert end == ((5, None), (6, None)) and page(sql, end[-1]) == ()
        assert all(row[1] is None for row in (*mid[1:], *end))
        print("stable rows: pages [2,1] -> [4,3] -> [5,6]; zero is priced, None remains None")

        cfg = dict(cfg, database="price_lab")
        with closing(pymysql.connect(**cfg)) as db, db.cursor() as snap:
            snap.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            snap.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            try:
                assert page(snap) == start
                # The already seen free offer moves after the cursor; a missing offer becomes cheap.
                admin.begin()
                try:
                    assert sql.execute(LIVE, (2, "99.00", True, 201, 1)) == 1
                    assert sql.execute(LIVE, (5, "1.00", True, 501, 0)) == 1
                    admin.commit()
                except BaseException:
                    admin.rollback()
                    raise
                live_next = page(sql, start[-1])
                assert ids(live_next) == (4, 2), "live cursor should see already seen item 2 again"
                live_end = page(sql, live_next[-1])
                assert ids(live_end) == (3, 6) and 5 not in ids(start + live_next + live_end)
                assert page(snap, start[-1]) == mid and page(snap, mid[-1]) == end
            finally:
                db.rollback()
        assert page(sql) == ((5, Decimal("1.00")), (1, nineteen))
        print("after publish: live cursor repeats 2 and misses newly priced 5; fixed snapshot returns original pages")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
