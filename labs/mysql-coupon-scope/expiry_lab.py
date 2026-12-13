"""Compare statement-start time with a fresh checkout decision after InnoDB locks."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
import signal
import sys
import time

import pymysql
from redeem_lab import HERE, cart_lock, observed_wait, quote, transaction
from verify import interrupt, main

LOCK = """SELECT used_cart_id FROM buyer_coupon
          WHERE buyer_id=%s AND coupon_id=%s FOR UPDATE"""
CLAIM = """UPDATE buyer_coupon
           SET used_cart_id=%s, used_utc=UTC_TIMESTAMP(6)
           WHERE buyer_id=%s AND coupon_id=%s AND used_cart_id IS NULL
             AND UTC_TIMESTAMP(6) < expires_utc"""


class InjectedFailure(Exception):
    pass


def checkout(cfg, cart, coupon, *, revision=1, lock_first=True, fail=False):
    buyer = 7  # Authenticated buyer in this fixture; never supplied by a browser.
    with transaction(cfg) as cur:
        current = cart_lock(cur, buyer, cart)
        if not current:
            return ("missing_cart",)
        cur.execute("""SELECT coupon_id,revision,pay_cent FROM checkout_order
                       WHERE buyer_id=%s AND cart_id=%s""", (buyer, cart))
        prior = cur.fetchone()
        if prior:
            return ("replay", int(prior[2])) if prior[:2] == (coupon, revision) else ("conflict",)
        if current != (revision,):
            return ("quote_changed",)
        cur.execute("SELECT revision FROM coupon_policy WHERE coupon_id=%s FOR SHARE", (coupon,))
        if cur.fetchone() != (1,):
            return ("quote_changed",)
        if lock_first:
            # No wall-clock expression in the read that may block.
            cur.execute(LOCK, (buyer, coupon))
            row = cur.fetchone()
            if row is None or row[0] is not None:
                return ("unavailable",)
        discount = quote(cur, buyer, cart, coupon)
        if discount is None:
            return ("unavailable",)
        cur.execute("""SELECT SUM(CAST(unit_price_cent AS DECIMAL(30,0)) * quantity)
                       FROM checkout_line WHERE buyer_id=%s AND cart_id=%s AND selected=1""",
                    (buyer, cart))
        subtotal = int(cur.fetchone()[0])
        # Production pattern here: this row is already ours, and pricing is complete.
        # Negative control omits LOCK, so this same statement may queue until after expiry.
        cur.execute(CLAIM, (cart, buyer, coupon))
        if cur.rowcount != 1:
            return ("unavailable",)
        if fail:
            raise InjectedFailure("between coupon claim and order insert")
        cur.execute("""INSERT INTO checkout_order
                       (buyer_id,cart_id,coupon_id,revision,coupon_revision,
                        subtotal_cent,discount_cent,pay_cent)
                       VALUES (%s,%s,%s,%s,1,%s,%s,%s)""",
                    (buyer, cart, coupon, revision, subtotal, discount, subtotal - discount))
        return ("created", subtotal - discount)


def wait_until_cutoff(cfg, coupon, *, require_future=False):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        limit = time.monotonic() + 8
        while time.monotonic() < limit:
            cur.execute("SELECT UTC_TIMESTAMP(6) >= expires_utc FROM buyer_coupon WHERE coupon_id=%s",
                        (coupon,))
            expired = bool(cur.fetchone()[0])
            if require_future:
                assert not expired, "The waiter must already be blocked before the deadline"
                return
            if expired:
                return
            time.sleep(0.025)
    raise AssertionError("Database deadline did not pass")


def state(cfg, coupon):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("""SELECT c.used_cart_id, c.used_utc < c.expires_utc,
                              UTC_TIMESTAMP(6) >= c.expires_utc, o.pay_cent
                       FROM buyer_coupon c LEFT JOIN checkout_order o
                       ON o.buyer_id=c.buyer_id AND o.coupon_id=c.coupon_id
                       WHERE c.buyer_id=7 AND c.coupon_id=%s""", (coupon,))
        cart, in_time, expired, paid = cur.fetchone()
        return cart, in_time, expired, None if paid is None else int(paid)


def run(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        print("MySQL 8.0.46 / InnoDB / TCP/TLS")
        cur.execute("CREATE DATABASE coupon_expiry_lab")
    cfg = dict(config, database="coupon_expiry_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        for name in ("schema.sql", "redeem-schema.sql", "redeem-policy-version.sql"):
            for ddl in (HERE / name).read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
        cur.execute("""ALTER TABLE buyer_coupon ADD expires_utc DATETIME(6) NOT NULL,
                       ADD used_utc DATETIME(6) NULL""")
        cur.executemany("""INSERT INTO coupon_policy (coupon_id,scope_mode,threshold_cent,discount_cent)
                           VALUES (%s,'SPU',10000,1500)""", [(n,) for n in range(101, 106)])
        cur.executemany("INSERT INTO coupon_spu VALUES (%s,11)", [(n,) for n in range(101, 106)])
        cur.executemany("""INSERT INTO buyer_coupon (buyer_id,coupon_id,expires_utc)
                           VALUES (7,%s,UTC_TIMESTAMP(6)+INTERVAL 5 MINUTE)""",
                        [(n,) for n in range(101, 106)])
        cur.executemany("INSERT INTO checkout_cart (buyer_id,cart_id) VALUES (7,%s)",
                        [(n,) for n in range(10, 16)])
        cur.executemany("INSERT INTO checkout_line VALUES (7,%s,%s,11,5000,1,1)",
                        [(c, line) for c in range(10, 16) for line in (1, 2)])

    for cart, coupon, lock_first in ((10, 101, False), (11, 102, True)):
        # Publish the deadline BEFORE holding the lock. Other sessions can see it.
        with transaction(cfg) as cur:
            cur.execute("""UPDATE buyer_coupon SET expires_utc=UTC_TIMESTAMP(6)+INTERVAL 3 SECOND
                           WHERE buyer_id=7 AND coupon_id=%s""", (coupon,))
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction(cfg) as holder:
                holder.execute(LOCK, (7, coupon))
                assert holder.fetchone() == (None,)
                pending = pool.submit(checkout, cfg, cart, coupon, lock_first=lock_first)
                observed_wait(cfg, "buyer_coupon")
                wait_until_cutoff(cfg, coupon, require_future=True)
                assert state(cfg, coupon) == (None, None, 0, None)
                wait_until_cutoff(cfg, coupon)
                assert state(cfg, coupon) == (None, None, 1, None)
            if lock_first:
                assert pending.result(timeout=8) == ("unavailable",)
                assert state(cfg, coupon) == (None, None, 1, None)
                print("lock then fresh conditional update: crossed cutoff while waiting; zero orders, no claim")
            else:
                assert pending.result(timeout=8) == ("created", 8500)
                assert state(cfg, coupon) == (10, 1, 1, 8500)
                print("single timed UPDATE after queueing: stale statement time allowed ¥85 order after expiry")

    assert checkout(cfg, 12, 103) == ("created", 8500)
    assert state(cfg, 103) == (12, 1, 0, 8500)
    try:
        checkout(cfg, 13, 104, fail=True)
    except InjectedFailure:
        assert state(cfg, 104) == (None, None, 0, None)
    else:
        raise AssertionError("fault injection did not run")
    assert checkout(cfg, 13, 104) == ("created", 8500)
    with transaction(cfg) as cur:
        # Equality only: freeze a private session's SQL clock to a single whole second.
        # This is not used for the real concurrency test above.
        cur.execute("SET SESSION timestamp=UNIX_TIMESTAMP()")
        cur.execute("SELECT UTC_TIMESTAMP(6)")
        exact = cur.fetchone()[0]
        cur.execute("UPDATE buyer_coupon SET expires_utc=%s WHERE buyer_id=7 AND coupon_id=105", (exact,))
        cur.execute(CLAIM, (14, 7, 105))
        assert cur.rowcount == 0
        cur.execute("UPDATE buyer_coupon SET expires_utc=%s WHERE buyer_id=7 AND coupon_id=105",
                    (exact + timedelta(microseconds=1),))
        cur.execute(CLAIM, (14, 7, 105))
        assert cur.rowcount == 1
        cur.execute("UPDATE buyer_coupon SET used_cart_id=NULL, used_utc=NULL WHERE coupon_id=105")
    # Use actual elapsed time for late replay, without changing a committed entitlement.
    with transaction(cfg) as cur:
        cur.execute("""UPDATE buyer_coupon SET expires_utc=UTC_TIMESTAMP(6)+INTERVAL 1 SECOND
                       WHERE coupon_id=105""")
    assert checkout(cfg, 14, 105) == ("created", 8500)
    wait_until_cutoff(cfg, 105)
    assert checkout(cfg, 14, 105) == ("replay", 8500)
    assert checkout(cfg, 14, 105, revision=2) == ("conflict",)
    assert checkout(cfg, 15, 105) == ("unavailable",)
    assert state(cfg, 105) == (14, 1, 1, 8500)
    print("strict equality rejected; one microsecond before allowed; claim rolled back on fault; "
          "late same-cart retry returns original ¥85; a different cart cannot use it")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
