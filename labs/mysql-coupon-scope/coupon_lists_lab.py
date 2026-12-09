"""Real MySQL checkout preview: classify each entitlement once, then partition the UI tabs."""
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import signal
import sys

import pymysql
from redeem_lab import edit_spu_coupon, preview_snapshot, transaction
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
LISTING = (HERE / "coupon-lists.sql").read_text()
# Negative control only. Models two legacy predicates over the same synthetic cart,
# not a production Mapper: full cart threshold + any match vs any non-match.
OLD = """
SELECT SUM(CAST(unit_price_cent AS DECIMAL(30,0))*quantity) >= 10000
       AND MAX(FIND_IN_SET(CAST(spu_id AS CHAR),'11') > 0),
       MAX(NOT FIND_IN_SET(CAST(spu_id AS CHAR),'11'))
FROM checkout_line WHERE buyer_id=7 AND cart_id=%s AND selected=1
"""


@dataclass(frozen=True)
class CouponRow:
    coupon_id: int
    cart_revision: int
    policy_revision: int
    scope: str
    matching_lines: int
    eligible_cent: int
    reason: str
    shortfall_cent: int | None
    applied_cent: int

    def scope_description(self):
        # Do not derive scope from product titles. Titles can decorate this separately.
        return {"ALL": "全场", "SPU": "仅限指定商品"}[self.scope]


def lists(cur, buyer, cart):
    cur.execute(LISTING, (buyer, cart))
    rows = tuple(CouponRow(coupon, cart_v, policy_v, scope, matched, int(cents), reason,
                           None if shortfall is None else int(shortfall), int(discount))
                 for coupon, cart_v, policy_v, scope, matched, cents, reason, shortfall, discount
                 in cur.fetchall())
    available = tuple(row for row in rows if row.reason == "AVAILABLE")
    unavailable = tuple(row for row in rows if row.reason != "AVAILABLE")
    return available, unavailable


def assert_partition(cur, cart, *, available_ids, expected=(101, 102, 103)):
    available, unavailable = lists(cur, 7, cart)
    all_rows = available + unavailable
    a, u = {x.coupon_id for x in available}, {x.coupon_id for x in unavailable}
    assert a == set(available_ids) and not a & u and a | u == set(expected)
    assert len(all_rows) == len(expected) and all(x.cart_revision == 1 for x in all_rows)
    return {row.coupon_id: row for row in all_rows}


def run(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        print("MySQL 8.0.46 / InnoDB / TCP/TLS")
        cur.execute("CREATE DATABASE coupon_lists_lab")
    cfg = dict(config, database="coupon_lists_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        for name in ("schema.sql", "redeem-schema.sql", "redeem-policy-version.sql"):
            for ddl in (HERE/name).read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
        cur.executemany("""INSERT INTO coupon_policy
                           (coupon_id,scope_mode,threshold_cent,discount_cent) VALUES (%s,%s,10000,1500)""",
                        [(101, "SPU"), (102, "ALL"), (103, "SPU"), (104, "ALL"), (105, "ALL")])
        cur.execute("INSERT INTO coupon_spu VALUES (101,11)")
        cur.executemany("INSERT INTO buyer_coupon VALUES (%s,%s,%s)",
                        [(7,101,None),(7,102,None),(7,103,None),(7,104,99),(8,105,None)])
        cur.executemany("INSERT INTO checkout_cart (buyer_id,cart_id) VALUES (%s,%s)",
                        [(7, c) for c in range(10,16)] + [(8,10)])
        cur.executemany("INSERT INTO checkout_line VALUES (%s,%s,%s,%s,%s,1,%s)", [
            (7,10,1,11,10000,1),(7,10,2,99,100,1),
            (7,11,1,11,1000,1),(7,11,2,99,9000,1),(7,11,3,11,99999,0),
            (7,12,1,99,10000,1),
            (7,13,1,11,0,1),(7,13,2,99,10000,1),
            (7,14,1,11,10000,0),
            (7,15,1,11,5000,1),(7,15,2,11,5000,1),
            (8,10,1,11,99999,1),
        ])
        for cart in (10, 11):
            cur.execute(OLD, (cart,))
            assert cur.fetchone() == (1, 1)
        exact = assert_partition(cur, 10, available_ids=(101, 102))
        short = assert_partition(cur, 11, available_ids=(102,))
        no_match = assert_partition(cur, 12, available_ids=(102,))
        zero = assert_partition(cur, 13, available_ids=(102,))
        no_selected = assert_partition(cur, 14, available_ids=())
        equal_lines = assert_partition(cur, 15, available_ids=(101,102))
        assert exact[101] == CouponRow(101,1,1,"SPU",1,10000,"AVAILABLE",0,1500)
        assert short[101] == CouponRow(101,1,1,"SPU",1,1000,"BELOW_THRESHOLD",9000,0)
        assert no_match[101] == CouponRow(101,1,1,"SPU",0,0,"NO_MATCHING_ITEM",None,0)
        assert zero[101] == CouponRow(101,1,1,"SPU",1,0,"NO_POSITIVE_AMOUNT",None,0)
        assert no_selected[101].reason == "NO_SELECTED_LINES"
        assert equal_lines[101].matching_lines == 2 and equal_lines[101].eligible_cent == 10000
        assert exact[103].reason == "SCOPE_NOT_CONFIGURED"
        assert exact[101].scope_description() == exact[103].scope_description() == "仅限指定商品"
        assert exact[102].scope_description() == "全场"
        assert lists(cur, 8, 999) == ((), ())
        assert tuple(x.coupon_id for x in lists(cur, 8, 10)[0]) == (105,)

    with preview_snapshot(cfg) as prior:
        assert assert_partition(prior, 10, available_ids=(101,102))[101] == exact[101]
        with transaction(cfg) as admin:
            assert edit_spu_coupon(admin, 101, 1, 10000, 1500, [99])
        assert assert_partition(prior, 10, available_ids=(101,102))[101] == exact[101]
        with preview_snapshot(cfg) as fresh:
            assert assert_partition(fresh, 10, available_ids=(102,))[101] == CouponRow(
                101,1,2,"SPU",1,100,"BELOW_THRESHOLD",9900,0
            )
            assert assert_partition(fresh, 12, available_ids=(101,102))[101].policy_revision == 2

    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT buyer_id,coupon_id,used_cart_id FROM buyer_coupon ORDER BY buyer_id,coupon_id")
        assert cur.fetchall() == ((7,101,None),(7,102,None),(7,103,None),(7,104,99),(8,105,None))
        cur.execute("SELECT COUNT(*) FROM checkout_order")
        assert cur.fetchone()[0] == 0
    print("Old predicates returned both lists for A100+B1 and A10+B90.")
    print("Single preview: A100+B1 available; A10+B90 below by 9000 cents; B-only has no match.")
    print("PASS: disjoint tabs cover unused owned coupons, missing scope/zero/empty separated, "
          "v1 unchanged in open snapshot and v2 short by 9900 cents, no redemption or order.")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(value).resolve() for value in sys.argv[1:]), exercise=run)
