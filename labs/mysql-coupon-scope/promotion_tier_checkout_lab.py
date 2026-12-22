"""Redeem exactly the confirmed coupon and highest attained tier in one checkout."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
import signal
import sys

import pymysql
from promotion_tiers_lab import tier_quote_sql
from expiry_lab import wait_until_cutoff
from redeem_lab import InjectedFailure, cart_lock, observed_wait, transaction
from verify import execute, interrupt, main

HERE = Path(__file__).resolve().parent
QUOTE = tier_quote_sql()


def place(cfg, buyer, cart, coupon, cart_rev, promo, promo_rev, confirmed_pay, *, before_save=None):
    """One checkout per cart; staged rules are append-only; cart and coupon share MySQL."""
    with transaction(cfg) as cur:
        locked = cart_lock(cur, buyer, cart)
        if locked is None:
            return ("cart_missing",)
        token = (coupon, cart_rev, promo, promo_rev)
        cur.execute("""SELECT coupon_id,cart_revision,promotion_id,promotion_revision,
                              reached_threshold_cent,promotion_cent,pay_cent
                       FROM tier_checkout_order WHERE buyer_id=%s AND cart_id=%s""", (buyer, cart))
        saved = cur.fetchone()
        if saved is not None:
            if saved[:4] != token or saved[-1] != confirmed_pay:
                return ("cart_already_submitted",)
            return ("replay", saved[4], int(saved[5]), int(saved[6]))
        if locked != (cart_rev,):
            return ("cart_quote_changed",)

        # Publishers take this row exclusively and never mutate an already published revision.
        cur.execute("SELECT revision FROM promotion_active WHERE promotion_id=%s FOR SHARE", (promo,))
        if cur.fetchone() != (promo_rev,):
            return ("promotion_quote_changed",)
        if coupon is not None:
            cur.execute("""SELECT used_cart_id FROM buyer_coupon
                           WHERE buyer_id=%s AND coupon_id=%s FOR UPDATE""", (buyer, coupon))
            if cur.fetchone() != (None,):
                return ("coupon_unavailable",)

        cur.execute(QUOTE, (buyer, cart, buyer, buyer, buyer, cart, promo))
        chosen = next((row for row in cur.fetchall() if row[0] == coupon), None)
        if chosen is None:
            return ("selection_no_longer_eligible",)
        _, revision, threshold, promo_cent, pay = chosen
        if revision != promo_rev or pay != confirmed_pay:
            return ("price_confirmation_changed",)
        cur.execute("""SELECT SUM(CAST(unit_price_cent AS DECIMAL(30,0))*quantity)
                       FROM checkout_line WHERE buyer_id=%s AND cart_id=%s AND selected=1""",
                    (buyer, cart))
        gross = cur.fetchone()[0]
        coupon_cent = gross - promo_cent - pay
        if coupon is not None:
            cur.execute("""UPDATE buyer_coupon SET used_cart_id=%s
                           WHERE buyer_id=%s AND coupon_id=%s AND used_cart_id IS NULL
                             AND (validity='NO_EXPIRY' OR
                                  (validity='AT_TIME' AND UTC_TIMESTAMP(6) < expires_utc))""",
                        (cart, buyer, coupon))
            if cur.rowcount != 1:
                return ("coupon_not_valid_now",)
        if before_save:
            before_save()
        cur.execute("""INSERT INTO tier_checkout_order VALUES
                       (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (buyer, cart, *token, threshold, gross, coupon_cent, promo_cent, pay))
        return ("created", threshold, int(promo_cent), int(pay))


def seed(config, database):
    with closing(pymysql.connect(**config)) as db:
        assert execute(db, "SELECT VERSION(), @@default_storage_engine") == (("8.0.46", "InnoDB"),)
        assert execute(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        execute(db, f"CREATE DATABASE {database}")
        db.select_db(database)
        for filename in ("schema.sql", "redeem-schema.sql", "promotion-tiers-schema.sql",
                         "promotion-tier-order.sql", "promotion-tier-validity.sql"):
            for stmt in (HERE / filename).read_text().split(";"):
                if stmt.strip():
                    execute(db, stmt)
        execute(db, """INSERT INTO coupon_policy VALUES
                       (101,'SPU',5000,1500),(102,'SPU',5000,1000)""")
        execute(db, "INSERT INTO coupon_spu VALUES (101,11),(102,11)")
        execute(db, """INSERT INTO buyer_coupon (buyer_id,coupon_id,validity)
                       VALUES (7,101,'NO_EXPIRY'),(7,102,'NO_EXPIRY')""")
        execute(db, "INSERT INTO checkout_cart (buyer_id,cart_id) VALUES (7,10),(7,11),(7,12)")
        execute(db, """INSERT INTO checkout_line VALUES
                       (7,10,1,11,6000,1,1),(7,10,2,99,5000,1,1),
                       (7,11,1,11,6000,1,1),(7,11,2,99,5000,1,1),
                       (7,12,1,11,6000,1,1),(7,12,2,99,4999,1,1)""")
        execute(db, """INSERT INTO promotion_revision VALUES
                       (1,1,'AFTER_COUPON'),(1,2,'AFTER_COUPON'),(1,3,'BEFORE_COUPON')""")
        execute(db, """INSERT INTO promotion_tier VALUES
                       (1,1,9500,500),(1,1,10000,2500),
                       (1,2,9500,600),(1,2,10000,2500),
                       (1,3,9500,1000),(1,3,10000,4000)""")
        execute(db, "INSERT INTO promotion_active VALUES (1,1)")
    return config | {"database": database}


def exercise(config, _):
    cfg = seed(config, "tier_checkout_lab")

    def state():
        with closing(pymysql.connect(**cfg)) as db:
            return (execute(db, "SELECT coupon_id,used_cart_id FROM buyer_coupon ORDER BY coupon_id"),
                    execute(db, """SELECT cart_id,coupon_id,promotion_revision,reached_threshold_cent,
                                          coupon_cent,promotion_cent,pay_cent
                                   FROM tier_checkout_order ORDER BY cart_id"""))

    empty = (((101,None),(102,None)), ())
    assert state() == empty
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(cfg) as cur:
            cur.execute("UPDATE promotion_active SET revision=2 WHERE promotion_id=1 AND revision=1")
            old = pool.submit(place, cfg, 7, 10, 101, 1, 1, 1, 9000)
            observed_wait(cfg, "promotion_active")
        assert old.result(timeout=6) == ("promotion_quote_changed",)
    assert state() == empty
    assert place(cfg, 7, 10, 101, 1, 1, 2, 9000) == ("price_confirmation_changed",)
    assert state() == empty

    def fail():
        raise InjectedFailure("between coupon mark and order")

    try:
        place(cfg, 7, 10, 101, 1, 1, 2, 8900, before_save=fail)
    except InjectedFailure:
        pass
    else:
        raise AssertionError("rollback test did not fail")
    assert state() == empty
    # The user retains 101, although option 102 would reach the higher tier and pay 7500.
    assert place(cfg, 7, 10, 101, 1, 1, 2, 8900) == ("created", 9500, 600, 8900)
    assert place(cfg, 7, 10, 102, 1, 1, 2, 7500) == ("cart_already_submitted",)
    assert place(cfg, 7, 11, 101, 1, 1, 2, 8900) == ("coupon_unavailable",)
    assert place(cfg, 7, 12, None, 1, 1, 2, 8499) == ("created", 10000, 2500, 8499)
    entered, release = Event(), Event()

    def hold():
        entered.set()
        if not release.wait(timeout=9):
            raise AssertionError("checkout test barrier timed out")

    def switch():
        with transaction(cfg) as cur:
            cur.execute("UPDATE promotion_active SET revision=3 WHERE promotion_id=1 AND revision=2")
            assert cur.rowcount == 1

    with ThreadPoolExecutor(max_workers=2) as pool:
        order = pool.submit(place, cfg, 7, 11, 102, 1, 1, 2, 7500, before_save=hold)
        try:
            assert entered.wait(timeout=5)
            admin = pool.submit(switch)
            observed_wait(cfg, "promotion_active")
        finally:
            release.set()
        assert order.result(timeout=6) == ("created", 10000, 2500, 7500)
        admin.result(timeout=6)
    assert place(cfg, 7, 11, 102, 1, 1, 2, 7500) == ("replay", 10000, 2500, 7500)
    assert state() == (((101,10),(102,11)), (
        (10,101,2,9500,1500,600,8900), (11,102,2,10000,1000,2500,7500),
        (12,None,2,10000,0,2500,8499)))
    print("v1 rejected after admin switch; v2 old confirmed price rejected without writes")
    print("chosen 101 -> tier 9500/pay 8900; chosen 102 -> tier 10000/pay 7500; no coupon -> 8499")
    print("failure rolls back coupon and order; admin waits for checkout; v3 does not reprice replay")
    exercise_expiry(config)


def exercise_expiry(config):
    cfg = seed(config, "tier_expiry_lab")
    with transaction(cfg) as cur:
        cur.execute("UPDATE promotion_active SET revision=2 WHERE promotion_id=1")
        cur.execute("""INSERT INTO coupon_policy VALUES
                       (103,'SPU',5000,1000),(104,'SPU',5000,1000)""")
        cur.execute("INSERT INTO coupon_spu VALUES (103,11),(104,11)")
        cur.execute("""INSERT INTO buyer_coupon (buyer_id,coupon_id,validity,expires_utc)
                       VALUES (7,103,'AT_TIME',UTC_TIMESTAMP(6)+INTERVAL 10 MINUTE),
                              (7,104,'UNKNOWN',NULL)""")
        cur.execute(QUOTE, (7,10,7,7,7,10,1))
        options = {row[0]: int(row[-1]) for row in cur.fetchall()}
        assert options[103] == options[102] == 7500 and options[None] == 8500

    def state():
        with closing(pymysql.connect(**cfg)) as db:
            return (execute(db, "SELECT coupon_id,used_cart_id FROM buyer_coupon ORDER BY coupon_id"),
                    execute(db, """SELECT cart_id,coupon_id,promotion_revision,pay_cent
                                   FROM tier_checkout_order ORDER BY cart_id"""))

    empty = (((101,None),(102,None),(103,None),(104,None)), ())
    with transaction(cfg) as cur:
        cur.execute("""UPDATE buyer_coupon SET expires_utc=UTC_TIMESTAMP(6)+INTERVAL 3 SECOND
                       WHERE buyer_id=7 AND coupon_id=103""")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(cfg) as holder:
            holder.execute("SELECT coupon_id FROM buyer_coupon "
                           "WHERE buyer_id=7 AND coupon_id=103 FOR UPDATE")
            assert holder.fetchone() == (103,)
            pending = pool.submit(place, cfg, 7, 10, 103, 1, 1, 2, 7500)
            observed_wait(cfg, "buyer_coupon")
            wait_until_cutoff(cfg, 103, require_future=True)
            wait_until_cutoff(cfg, 103)
            assert state() == empty
        assert pending.result(timeout=8) == ("coupon_not_valid_now",)
    assert state() == empty  # No order, no fallback to the equally priced coupon 102.
    assert place(cfg, 7, 10, 104, 1, 1, 2, 7500) == ("coupon_not_valid_now",)
    assert state() == empty
    # Positive control: a new, explicitly confirmed no-expiry coupon works.
    assert place(cfg, 7, 10, 102, 1, 1, 2, 7500) == ("created", 10000, 2500, 7500)

    # Separate timed entitlement for pre-deadline success and real post-deadline replay.
    with transaction(cfg) as cur:
        cur.execute("INSERT INTO coupon_policy VALUES (105,'SPU',5000,1000)")
        cur.execute("INSERT INTO coupon_spu VALUES (105,11)")
        cur.execute("""INSERT INTO buyer_coupon (buyer_id,coupon_id,validity,expires_utc)
                       VALUES (7,105,'AT_TIME',UTC_TIMESTAMP(6)+INTERVAL 2 SECOND)""")
    assert place(cfg, 7, 11, 105, 1, 1, 2, 7500) == ("created",10000,2500,7500)
    wait_until_cutoff(cfg, 105)
    with transaction(cfg) as cur:
        cur.execute("UPDATE promotion_active SET revision=3 WHERE promotion_id=1")
    assert place(cfg, 7, 11, 105, 1, 1, 2, 7500) == ("replay",10000,2500,7500)
    assert state() == (((101,None),(102,10),(103,None),(104,None),(105,11)),
                       ((10,102,2,7500),(11,105,2,7500)))
    print("PASS actual lock waits across expiry: ¥75 selected coupon rejected, no order, no equal-price fallback")
    print("PASS unknown/null rejected, explicit no-expiry accepted; committed ¥75 replay survives expiry and reprice")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions require python without -O")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
