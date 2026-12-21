"""One coupon + highest attained tier of one order promotion, MySQL quote only."""
from contextlib import closing
from pathlib import Path
import signal
import sys
import pymysql

from verify import execute as sql, interrupt, main

HERE = Path(__file__).resolve().parent


def tier_quote_sql():
    marker = "/* INSERT_FIXED_COUPON_QUERY */"
    template = (HERE / "promotion-tiers-quote.sql").read_text()
    assert template.count(marker) == 1
    return template.replace(marker, (HERE / "quote.sql").read_text().strip().removesuffix(";"))


def exercise(cfg, _):
    query = tier_quote_sql()
    with closing(pymysql.connect(**cfg)) as writer:
        assert sql(writer, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(writer, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(writer, "CREATE DATABASE multi_tier_coupon")
        writer.select_db("multi_tier_coupon")
        for filename in ("schema.sql", "redeem-schema.sql", "promotion-tiers-schema.sql"):
            for ddl in (HERE / filename).read_text().split(";"):
                if ddl.strip():
                    sql(writer, ddl)
        sql(writer, """INSERT INTO coupon_policy VALUES
                      (101,'SPU',5000,1500),(102,'SPU',5000,1000),(103,'SPU',5000,2000),
                      (104,'SPU',1,4000)""")
        sql(writer, "INSERT INTO coupon_spu VALUES (101,11),(102,11),(103,11),(104,808)")
        sql(writer, "INSERT INTO buyer_coupon VALUES (7,101,NULL),(7,102,NULL),(7,103,55),(7,104,NULL)")
        sql(writer, """INSERT INTO checkout_line VALUES
                      (7,10,1,11,3000,2,1),(7,10,2,99,5000,1,1),(7,10,3,808,9900,1,0)""")
        sql(writer, "INSERT INTO promotion_revision VALUES (1,1,'AFTER_COUPON'),(1,2,'BEFORE_COUPON')")
        sql(writer, """INSERT INTO promotion_tier VALUES
                      (1,1,9500,500),(1,1,10000,2500),
                      (1,2,9500,1000),(1,2,10000,4000)""")
        sql(writer, "INSERT INTO promotion_active VALUES (1,1)")
        local = cfg | {"database": "multi_tier_coupon"}
        with closing(pymysql.connect(**local)) as reader:
            def quote():
                return tuple((coupon,rev,threshold,int(discount),int(pay)) for
                             coupon,rev,threshold,discount,pay in sql(reader, query, (7,10,7,7,7,10,1)))

            after = ((102,1,10000,2500,7500),(None,1,10000,2500,8500),(101,1,9500,500,9000))
            assert quote() == after
            print("11000 AFTER: small coupon 7500; no coupon 8500; larger coupon falls to lower tier 9000")
            sql(writer, "UPDATE checkout_line SET unit_price_cent=4999 WHERE buyer_id=7 AND cart_id=10 AND line_id=2")
            assert quote() == ((None,1,10000,2500,8499),(101,1,None,0,9499),(102,1,9500,500,9499))
            print("one cent lower: no coupon 8499 wins; larger coupon reaches no tier")
            sql(writer, "UPDATE checkout_line SET unit_price_cent=5000 WHERE buyer_id=7 AND cart_id=10 AND line_id=2")
            sql(reader, "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            sql(reader, "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            assert quote() == after
            sql(writer, "UPDATE promotion_active SET revision=2 WHERE promotion_id=1 AND revision=1")
            assert quote() == after
            reader.commit()
            assert quote() == ((101,2,10000,4000,5500),(102,2,10000,4000,6000),(None,2,10000,4000,7000))
            print("published v2 BEFORE: old snapshot unchanged; new quote chooses largest coupon at 5500")
            assert sql(reader, "SELECT COUNT(*) FROM checkout_order") == ((0,),)
            assert sql(reader, "SELECT coupon_id,used_cart_id FROM buyer_coupon ORDER BY coupon_id") == (
                (101,None),(102,None),(103,55),(104,None))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without optimization; assertions required")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
