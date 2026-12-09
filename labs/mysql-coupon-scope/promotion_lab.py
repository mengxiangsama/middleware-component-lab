"""Real MySQL quote stage: one coupon plus one independently configured order promotion."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
BEFORE = "BEFORE_COUPON"
AFTER = "AFTER_COUPON"


def query():
    # Both fragments are fixed files shipped in this repository. The request supplies no SQL.
    marker = "/* INSERT_FIXED_COUPON_QUERY */"
    template = (HERE / "promotion-quote.sql").read_text()
    if template.count(marker) != 1:
        raise RuntimeError("unexpected SQL template")
    return template.replace(marker, (HERE / "quote.sql").read_text().strip().removesuffix(";"))


def price(cur, sql, buyer, cart, basis, threshold=10000, promo=2000):
    if (basis not in (BEFORE, AFTER) or type(threshold) is not int or type(promo) is not int
            or not 0 <= threshold <= 2**63 - 1 or not 1 <= promo <= 2**63 - 1):
        raise ValueError("invalid promotion rule")
    cur.execute(sql, (buyer, cart, buyer, buyer, buyer, cart, basis, threshold, promo))
    return tuple((row[0], *(int(value) for value in row[1:])) for row in cur.fetchall())


def run(config, _data):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        cipher = cur.fetchone()[1]
        assert cipher
        print("MySQL 8.0.46 InnoDB/TLS", cipher)
        cur.execute("CREATE DATABASE coupon_promotion_lab")
    config = dict(config, database="coupon_promotion_lab")
    sql = query()
    with (closing(pymysql.connect(**config)) as writer, writer.cursor() as w,
          closing(pymysql.connect(**config)) as reader, reader.cursor() as r):
        for name in ("schema.sql", "redeem-schema.sql"):
            for ddl in (HERE / name).read_text().split(";"):
                if ddl.strip():
                    w.execute(ddl)
        w.executemany("INSERT INTO coupon_policy VALUES (%s,%s,%s,%s)", [
            (101, "SPU", 5000, 1500), (102, "SPU", 5000, 1000),
            (104, "SPU", 5000, 1000), (105, "ALL", 1, 9000),
        ])
        w.executemany("INSERT INTO coupon_spu VALUES (%s,%s)", [(101, 11), (102, 11), (104, 11)])
        w.executemany("INSERT INTO buyer_coupon VALUES (%s,%s,NULL)", [(7, 101), (7, 102), (8, 105)])
        w.executemany("INSERT INTO checkout_line VALUES (%s,%s,%s,%s,%s,%s,%s)", [
            (7, 10, 1, 11, 3000, 2, 1), (7, 10, 2, 99, 5000, 1, 1),
            (7, 10, 3, 11, 90000, 1, 0), (8, 10, 1, 11, 95000, 1, 1),
            (7, 12, 1, 11, 4999, 1, 1), (7, 12, 2, 99, 6001, 1, 1),
        ])
        before = price(r, sql, 7, 10, BEFORE)
        after = price(r, sql, 7, 10, AFTER)
        assert before == ((101, 11000, 1500, 11000, 2000, 7500),
                          (102, 11000, 1000, 11000, 2000, 8000),
                          (None, 11000, 0, 11000, 2000, 9000)), before
        assert after == ((102, 11000, 1000, 10000, 2000, 8000),
                         (None, 11000, 0, 11000, 2000, 9000),
                         (101, 11000, 1500, 9500, 0, 9500)), after
        for (label, rows) in (("before coupon", before), ("after coupon", after)):
            print(label, [(row[0], row[-1]) for row in rows])

        w.execute("UPDATE checkout_line SET unit_price_cent=4999 "
                  "WHERE buyer_id=7 AND cart_id=10 AND line_id=2")
        below = price(r, sql, 7, 10, AFTER)
        assert below == ((None, 10999, 0, 10999, 2000, 8999),
                         (101, 10999, 1500, 9499, 0, 9499),
                         (102, 10999, 1000, 9999, 0, 9999)), below
        scope = price(r, sql, 7, 12, AFTER)
        assert scope == ((None, 11000, 0, 11000, 2000, 9000),), scope
        assert price(r, sql, 7, 999, AFTER) == ()
        print("price reduced by 1 cent", [(row[0], row[-1]) for row in below],
              "; scope only 4999", [(row[0], row[-1]) for row in scope])

        # Single-use state (supplied by the fixture, not changed by quoting).
        w.execute("UPDATE buyer_coupon SET used_cart_id=77 WHERE buyer_id=7 AND coupon_id=101")
        tie = price(r, sql, 7, 10, AFTER, promo=1000)
        assert tuple((row[0], row[-1]) for row in tie) == ((None, 9999), (102, 9999)), tie
        w.execute("UPDATE checkout_line SET unit_price_cent=5000 "
                  "WHERE buyer_id=7 AND cart_id=10 AND line_id=2")
        w.execute("INSERT INTO buyer_coupon VALUES (7,104,NULL)")
        equal = price(r, sql, 7, 10, AFTER)
        assert tuple((row[0], row[-1]) for row in equal) == ((102, 8000), (104, 8000), (None, 9000)), equal
        capped = price(r, sql, 7, 10, BEFORE, promo=20000)
        assert all(row[-1] == 0 and row[2] + row[4] == row[1] for row in capped), capped
        for invalid in [("UNKNOWN", 10000, 2000), (AFTER, -1, 2000), (AFTER, 10000, 0)]:
            try:
                price(r, sql, 7, 10, *invalid)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid promotion accepted")
        r.execute("SELECT coupon_id,used_cart_id FROM buyer_coupon WHERE buyer_id=7 ORDER BY coupon_id")
        assert r.fetchall() == ((101, 77), (102, None), (104, None))
        r.execute("SELECT COUNT(*) FROM checkout_order")
        assert r.fetchone()[0] == 0
        print("PASS: tie prefers no coupon then stable ID; used coupon excluded; no negative total, redemption or order")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(value).resolve() for value in sys.argv[1:]), exercise=run)
