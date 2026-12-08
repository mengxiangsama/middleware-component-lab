"""Reuse the real pricing query inside an isolated single-database checkout."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
import signal
import sys
from threading import Event
import time

import pymysql
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
QUOTE = (HERE / "quote.sql").read_text()


class InjectedFailure(Exception):
    pass


@contextmanager
def transaction(cfg):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        # Stable only under the cart/entitlement locks below, not a preview snapshot.
        cur.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.begin()
        try:
            yield cur
            db.commit()
        except BaseException:
            db.rollback()
            raise


def cart_lock(cur, buyer, cart):
    cur.execute("SELECT revision FROM checkout_cart WHERE buyer_id=%s AND cart_id=%s FOR UPDATE",
                (buyer, cart))
    return cur.fetchone()


def quote(cur, buyer, cart, coupon):
    cur.execute(QUOTE, (buyer, cart, buyer))
    return next((int(discount) for key, _, discount in cur.fetchall() if key == coupon), None)


def place(cfg, buyer, cart, coupon, expected_revision, *, before_order=None):
    """Return a stored result for replay; never reprice an already committed order."""
    with transaction(cfg) as cur:
        found = cart_lock(cur, buyer, cart)
        if found is None:
            return ("cart_missing",)
        cur.execute("""SELECT coupon_id, revision, subtotal_cent, discount_cent, pay_cent
                       FROM checkout_order WHERE buyer_id=%s AND cart_id=%s""", (buyer, cart))
        saved = cur.fetchone()
        if saved:
            if saved[:2] != (coupon, expected_revision):
                return ("cart_already_submitted",)
            return ("replay", cart, *(int(value) for value in saved[2:]))
        if found[0] != expected_revision:
            return ("quote_changed",)
        # All checkouts take the cart first, then the buyer's issued coupon.
        cur.execute("""SELECT used_cart_id FROM buyer_coupon
                       WHERE buyer_id=%s AND coupon_id=%s FOR UPDATE""", (buyer, coupon))
        entitlement = cur.fetchone()
        if entitlement is None:
            return ("coupon_missing",)
        if entitlement[0] is not None:
            return ("coupon_used",)
        discount = quote(cur, buyer, cart, coupon)
        if discount is None:
            return ("coupon_ineligible",)
        cur.execute("""SELECT SUM(CAST(unit_price_cent AS DECIMAL(30,0)) * quantity)
                       FROM checkout_line WHERE buyer_id=%s AND cart_id=%s AND selected=1""",
                    (buyer, cart))
        subtotal = int(cur.fetchone()[0])
        cur.execute("""UPDATE buyer_coupon SET used_cart_id=%s
                       WHERE buyer_id=%s AND coupon_id=%s AND used_cart_id IS NULL""",
                    (cart, buyer, coupon))
        if cur.rowcount != 1:
            raise RuntimeError("coupon state invariant broken")
        if before_order:
            before_order()
        cur.execute("""INSERT INTO checkout_order VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                    (buyer, cart, coupon, expected_revision, subtotal, discount, subtotal - discount))
        return ("created", cart, subtotal, discount, subtotal - discount)


def reprice(cur, buyer, cart, price):
    assert cart_lock(cur, buyer, cart)
    cur.execute("""UPDATE checkout_line SET unit_price_cent=%s
                   WHERE buyer_id=%s AND cart_id=%s AND line_id=2""", (price, buyer, cart))
    assert cur.rowcount == 1
    cur.execute("UPDATE checkout_cart SET revision=revision+1 WHERE buyer_id=%s AND cart_id=%s",
                (buyer, cart))


def observed_wait(cfg, table):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        end = time.monotonic() + 4
        while time.monotonic() < end:
            cur.execute("""SELECT COUNT(*) FROM performance_schema.data_lock_waits AS w
                           JOIN performance_schema.data_locks AS r
                             ON r.ENGINE=w.ENGINE AND r.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                           WHERE r.OBJECT_SCHEMA=DATABASE() AND r.OBJECT_NAME=%s
                             AND r.INDEX_NAME='PRIMARY' AND r.LOCK_TYPE='RECORD'""", (table,))
            if cur.fetchone()[0] > 0:
                print("observed InnoDB PRIMARY record wait:", table)
                return
            time.sleep(0.025)
    raise AssertionError(f"no observed wait on {table}")


def run(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        version, engine = cur.fetchone()
        assert version.startswith("8.0.46") and engine == "InnoDB"
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        print("server", version, engine, "over TLS")
        cur.execute("CREATE DATABASE coupon_redeem_lab")
    cfg = dict(config, database="coupon_redeem_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        for name in ("schema.sql", "redeem-schema.sql"):
            for ddl in (HERE / name).read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
        cur.executemany("INSERT INTO coupon_policy VALUES (%s,'SPU',10000,1500)",
                        [(key,) for key in (101, 102, 103)])
        cur.executemany("INSERT INTO coupon_spu VALUES (%s,11)", [(key,) for key in (101, 102, 103)])
        cur.executemany("INSERT INTO buyer_coupon (buyer_id, coupon_id) VALUES (7,%s)",
                        [(key,) for key in (101, 102, 103)])
        cur.executemany("INSERT INTO checkout_cart (buyer_id, cart_id) VALUES (%s,%s)",
                        [(7, cart) for cart in (10, 20, 30, 31)] + [(8, 40)])
        cur.executemany("INSERT INTO checkout_line VALUES (%s,%s,%s,11,5000,1,1)",
                        [(7, cart, line) for cart in (10, 20, 30, 31) for line in (1, 2)] + [
                            (8, 40, 1), (8, 40, 2)])
        assert quote(cur, 7, 10, 101) == 1500

    # New price is uncommitted while checkout actually waits on the same cart root.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(cfg) as cur:
            reprice(cur, 7, 10, 4999)
            pending = pool.submit(place, cfg, 7, 10, 101, 1)
            observed_wait(cfg, "checkout_cart")
        assert pending.result(timeout=6) == ("quote_changed",)
    assert place(cfg, 7, 10, 101, 2) == ("coupon_ineligible",)
    assert place(cfg, 7, 40, 101, 1) == ("cart_missing",)
    assert place(cfg, 8, 40, 101, 1) == ("coupon_missing",)

    def fail():
        raise InjectedFailure("after marking coupon, before inserting order")

    try:
        place(cfg, 7, 20, 102, 1, before_order=fail)
    except InjectedFailure:
        pass
    else:
        raise AssertionError("failure was not exercised")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT used_cart_id FROM buyer_coupon WHERE buyer_id=7 AND coupon_id=102")
        assert cur.fetchone() == (None,)
        cur.execute("SELECT COUNT(*) FROM checkout_order")
        assert cur.fetchone() == (0,)
    assert place(cfg, 7, 20, 102, 1) == ("created", 20, 10000, 1500, 8500)

    entered, release = Event(), Event()

    def hold():
        entered.set()
        if not release.wait(7):
            raise AssertionError("race gate timed out")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(place, cfg, 7, 30, 103, 1, before_order=hold)
        try:
            assert entered.wait(4)
            second = pool.submit(place, cfg, 7, 31, 103, 1)
            observed_wait(cfg, "buyer_coupon")
        finally:
            release.set()
        assert first.result(timeout=6) == ("created", 30, 10000, 1500, 8500)
        assert second.result(timeout=6) == ("coupon_used",)

    assert place(cfg, 7, 30, 103, 1) == ("replay", 30, 10000, 1500, 8500)
    assert place(cfg, 7, 30, 102, 1) == ("cart_already_submitted",)
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT coupon_id,used_cart_id FROM buyer_coupon ORDER BY coupon_id")
        coupons = cur.fetchall()
        cur.execute("""SELECT cart_id,coupon_id,subtotal_cent,discount_cent,pay_cent
                       FROM checkout_order ORDER BY cart_id""")
        orders = tuple(tuple(int(col) for col in row) for row in cur.fetchall())
        assert coupons == ((101, None), (102, 20), (103, 30)), coupons
        assert orders == ((20, 102, 10000, 1500, 8500), (30, 103, 10000, 1500, 8500)), orders
        print("coupons", coupons, "orders", orders)
    print("PASS: stale revision, 9999 cents rejected, ownership, rollback, one winner, same-cart replay")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    assert len(sys.argv) == 4
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
