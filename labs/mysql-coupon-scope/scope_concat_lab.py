"""Compare only synthetic coupon quotes on a disposable MySQL."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import execute, interrupt, main

HERE = Path(__file__).resolve().parent


def run(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        execute(admin, "CREATE DATABASE coupon_concat")
    with closing(pymysql.connect(**dict(cfg, database="coupon_concat"))) as db:
        for ddl in (HERE / "schema.sql").read_text().split(";"):
            if ddl.strip():
                execute(db, ddl)
        with db.cursor() as c:
            c.executemany("INSERT INTO coupon_policy VALUES(%s,%s,10000,1500)",
                          [(101, "SPU"), (102, "SPU"), (103, "ALL")])
            c.executemany("INSERT INTO coupon_spu VALUES(101,%s)", [(7,), (12345,)])
            c.executemany("INSERT INTO buyer_coupon VALUES(1,%s)", [(101,), (102,), (103,)])
            c.executemany("INSERT INTO checkout_line VALUES(1,%s,1,%s,10000,1,1)",
                          [(1, 123), (2, 12345), (3, 7)])
        execute(db, "SET SESSION group_concat_max_len=5")
        with db.cursor() as c:
            c.execute("SELECT GROUP_CONCAT(spu_id ORDER BY spu_id) "
                      "FROM coupon_spu WHERE coupon_id=101")
            reduced = c.fetchone()[0]
            c.execute("SHOW WARNINGS")
            warnings = {row[1] for row in c.fetchall()}
        assert reduced == "7,123" and 1260 in warnings, (reduced, warnings)
        # Negative control: materializing the scope as a truncated CSV changes its meaning.
        wrong = execute(db, """SELECT cart_id FROM checkout_line WHERE buyer_id=1
                    AND selected=1 AND unit_price_cent*quantity>=10000
                    AND FIND_IN_SET(CAST(spu_id AS CHAR), %s)>0 ORDER BY cart_id""", (reduced,))
        assert wrong == ((1,), (3,)), wrong

        query = (HERE / "quote.sql").read_text()
        def quote(cart):
            return tuple((cid, int(e), int(d))
                         for cid, e, d in execute(db, query, (1, cart, 1)))

        corrected = [quote(cart) for cart in range(1, 4)]
        assert corrected == [
            ((103, 10000, 1500),),
            ((101, 10000, 1500), (103, 10000, 1500)),
            ((101, 10000, 1500), (103, 10000, 1500)),
        ], corrected
        # Relation-based matching does not depend on that session variable.
        execute(db, "SET SESSION group_concat_max_len=1024")
        assert [quote(cart) for cart in range(1, 4)] == corrected
        print("MySQL", execute(db, "SELECT VERSION()")[0][0], "warning", sorted(warnings))
        print("truncated scope:", reduced, "old coupon 101 carts: [1,3]; exact: [2,3]")
        print("SPU empty 102 never available; explicit ALL 103 available in all carts")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=run)
