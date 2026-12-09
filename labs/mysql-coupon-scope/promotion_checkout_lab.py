"""Run one coupon + one order promotion inside a real InnoDB checkout transaction."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
import signal
import sys

import pymysql
from promotion_lab import AFTER, BEFORE, price, query
from redeem_lab import InjectedFailure, cart_lock, observed_wait, reprice, transaction
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
QUOTE = query()


def place(cfg, buyer, cart, selected_coupon, cart_revision, promo_revision, *, before_insert=None):
    # Cart identifies one checkout attempt in this lab; there is exactly one campaign.
    with transaction(cfg) as cur:
        locked_cart = cart_lock(cur, buyer, cart)
        if locked_cart is None:
            return ("cart_missing",)
        cur.execute("""SELECT coupon_id, cart_revision, promotion_revision, threshold_basis,
                              subtotal_cent, coupon_cent, promotion_cent, pay_cent
                       FROM promotion_checkout_order WHERE buyer_id=%s AND cart_id=%s""", (buyer, cart))
        saved = cur.fetchone()
        if saved:
            if saved[:3] != (selected_coupon, cart_revision, promo_revision):
                return ("cart_already_submitted",)
            return ("replay", saved[3], *(int(v) for v in saved[4:]))
        if locked_cart[0] != cart_revision:
            return ("cart_quote_changed",)
        # A shared lock allows different checkouts to read concurrently but
        # prevents the admin from changing this active rule until commit.
        cur.execute("""SELECT revision, threshold_basis, threshold_cent, amount_cent
                       FROM order_promotion_current WHERE promotion_id=1 FOR SHARE""")
        rule = cur.fetchone()
        if rule is None or rule[0] != promo_revision:
            return ("promotion_quote_changed",)
        _, basis, threshold, amount = rule
        if selected_coupon is not None:
            cur.execute("""SELECT used_cart_id FROM buyer_coupon
                           WHERE buyer_id=%s AND coupon_id=%s FOR UPDATE""", (buyer, selected_coupon))
            entitlement = cur.fetchone()
            if entitlement is None or entitlement[0] is not None:
                return ("coupon_unavailable",)
        # The independent-promotion fixture keeps coupon policy/range immutable.
        # In the bundle fixture every policy/range writer first locks this same
        # promotion root exclusively. Only price the user's chosen option.
        chosen = next((row for row in price(cur, QUOTE, buyer, cart, basis, threshold, amount)
                       if row[0] == selected_coupon), None)
        if chosen is None:
            return ("selection_no_longer_eligible",)
        _, subtotal, coupon, _, promo, payable = chosen
        if selected_coupon is not None:
            cur.execute("""UPDATE buyer_coupon SET used_cart_id=%s
                           WHERE buyer_id=%s AND coupon_id=%s AND used_cart_id IS NULL""",
                        (cart, buyer, selected_coupon))
            if cur.rowcount != 1:
                raise RuntimeError("coupon state invariant broken")
        if before_insert:
            before_insert()
        cur.execute("""INSERT INTO promotion_checkout_order
                          (buyer_id,cart_id,coupon_id,cart_revision,promotion_revision,threshold_basis,
                           threshold_cent,amount_cent,subtotal_cent,coupon_cent,promotion_cent,pay_cent)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (buyer, cart, selected_coupon, cart_revision, promo_revision, basis,
                     threshold, amount, subtotal, coupon, promo, payable))
        return ("created", basis, subtotal, coupon, promo, payable)


def state(cfg):
    # Read from a separate connection, observing committed business state only.
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT coupon_id,used_cart_id FROM buyer_coupon WHERE buyer_id=7 ORDER BY coupon_id")
        coupons = cur.fetchall()
        cur.execute("""SELECT cart_id,coupon_id,cart_revision,promotion_revision,threshold_basis,
                              threshold_cent,amount_cent,subtotal_cent,coupon_cent,promotion_cent,pay_cent
                       FROM promotion_checkout_order ORDER BY cart_id""")
        orders = tuple((*row[:7], *(int(v) for v in row[7:])) for row in cur.fetchall())
        return coupons, orders


def run(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        print("MySQL 8.0.46 / InnoDB / READ COMMITTED / TLS")
        cur.execute("CREATE DATABASE coupon_promotion_checkout_lab")
    cfg = dict(config, database="coupon_promotion_checkout_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        for name in ("schema.sql", "redeem-schema.sql", "promotion-checkout-schema.sql"):
            for ddl in (HERE / name).read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
        cur.executemany("INSERT INTO coupon_policy VALUES (%s,'SPU',5000,%s)", [(101, 1500), (102, 1000)])
        cur.executemany("INSERT INTO coupon_spu VALUES (%s,11)", [(101,), (102,)])
        cur.executemany("INSERT INTO buyer_coupon VALUES (7,%s,NULL)", [(101,), (102,)])
        cur.executemany("INSERT INTO checkout_cart (buyer_id,cart_id) VALUES (7,%s)", [(10,), (11,), (12,)])
        cur.executemany("INSERT INTO checkout_line VALUES (7,%s,%s,%s,%s,1,1)", [
            (10, 1, 11, 6000), (10, 2, 99, 5000), (11, 1, 11, 6000), (11, 2, 99, 5000),
            (12, 1, 11, 4999), (12, 2, 99, 6001),
        ])
        cur.execute("INSERT INTO order_promotion_current VALUES (1,1,%s,10000,2000)", (BEFORE,))
        assert price(cur, QUOTE, 7, 10, BEFORE)[0][-1] == 7500
    empty = (((101, None), (102, None)), ())
    assert state(cfg) == empty

    # Hold the admin's uncommitted promotion change while the checkout tries
    # to lock that exact row. Confirm waiting from a third MySQL connection.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(cfg) as cur:
            cur.execute("""UPDATE order_promotion_current SET revision=revision+1,threshold_basis=%s
                           WHERE promotion_id=1""", (AFTER,))
            pending = pool.submit(place, cfg, 7, 10, 101, 1, 1)
            observed_wait(cfg, "order_promotion_current")
        result = pending.result(timeout=6)
        assert result == ("promotion_quote_changed",), result
    assert state(cfg) == empty
    print("old promotion revision rejected; no quote-induced order or coupon use")

    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        assert price(cur, QUOTE, 7, 10, AFTER)[0] == (102, 11000, 1000, 10000, 2000, 8000)
    # Checkout separately receives the user's explicitly confirmed 101
    # even though the fresh recommendation is 102.
    def fail():
        raise InjectedFailure("after marking the coupon, before inserting the order")

    try:
        place(cfg, 7, 10, 101, 1, 2, before_insert=fail)
    except InjectedFailure:
        pass
    else:
        raise AssertionError("coupon rollback was not exercised")
    assert state(cfg) == empty
    assert place(cfg, 7, 10, 101, 1, 2) == ("created", AFTER, 11000, 1500, 0, 9500)
    first = (10, 101, 1, 2, AFTER, 10000, 2000, 11000, 1500, 0, 9500)
    assert state(cfg) == (((101, 10), (102, None)), (first,))
    assert place(cfg, 7, 10, 102, 1, 2) == ("cart_already_submitted",)
    assert place(cfg, 7, 11, 101, 1, 2) == ("coupon_unavailable",)
    assert place(cfg, 7, 12, 102, 1, 2) == ("selection_no_longer_eligible",)

    with transaction(cfg) as cur:
        reprice(cur, 7, 11, 4999)
    assert place(cfg, 7, 11, 102, 1, 2) == ("cart_quote_changed",)
    assert state(cfg) == (((101, 10), (102, None)), (first,))
    # Reverse the race: checkout takes the rule lock, then an administrator
    # changing v2 to v3 must wait. The confirmed no-coupon order keeps v2 amounts.
    entered, release = Event(), Event()

    def hold():
        entered.set()
        if not release.wait(10):
            raise AssertionError("checkout race gate timed out")

    def lower_promotion():
        with transaction(cfg) as cur:
            cur.execute("""UPDATE order_promotion_current SET revision=revision+1,amount_cent=500
                           WHERE promotion_id=1 AND revision=2""")
            assert cur.rowcount == 1

    with ThreadPoolExecutor(max_workers=2) as pool:
        checkout = pool.submit(place, cfg, 7, 11, None, 2, 2, before_insert=hold)
        try:
            assert entered.wait(5)
            editor = pool.submit(lower_promotion)
            observed_wait(cfg, "order_promotion_current")
        finally:
            release.set()
        assert checkout.result(timeout=6) == ("created", AFTER, 10999, 0, 2000, 8999)
        editor.result(timeout=6)

    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT revision,amount_cent FROM order_promotion_current WHERE promotion_id=1")
        assert cur.fetchone() == (3, 500)
        assert next(row for row in price(cur, QUOTE, 7, 11, AFTER, promo=500) if row[0] is None)[-1] == 10499
    assert place(cfg, 7, 10, 101, 1, 2) == ("replay", AFTER, 11000, 1500, 0, 9500)
    assert place(cfg, 7, 11, None, 2, 2) == ("replay", AFTER, 10999, 0, 2000, 8999)
    coupons, orders = state(cfg)
    assert coupons == ((101, 10), (102, None)), coupons
    assert orders == (first, (11, None, 2, 2, AFTER, 10000, 2000, 10999, 0, 2000, 8999)), orders
    print("orders", orders, "coupons", coupons)
    print("PASS: stale revisions, selected coupon unchanged, rollback, no coupon and durable replay")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(value).resolve() for value in sys.argv[1:]), exercise=run)
