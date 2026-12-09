"""Compare a split-read quote with an atomically published coupon/promotion rule."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
import signal
import sys

import pymysql
from promotion_checkout_lab import HERE, QUOTE, place, state
from promotion_lab import AFTER, BEFORE, price
from redeem_lab import InjectedFailure, observed_wait, preview_snapshot, transaction
from verify import interrupt, main


def promotion(cur, *, lock=False):
    sql = """SELECT revision, threshold_basis, threshold_cent, amount_cent
             FROM order_promotion_current WHERE promotion_id=1"""
    cur.execute(sql + (" FOR UPDATE" if lock else ""))
    rule = cur.fetchone()
    if rule is None:
        raise RuntimeError("bundle root missing")
    return rule


def publish_locked(cur, expected, *, spu, coupon_cent, basis, promotion_cent):
    """One publisher transaction; never write covered coupon rows before locking the root."""
    if promotion(cur, lock=True)[0] != expected:
        return False
    cur.execute("UPDATE coupon_policy SET discount_cent=%s WHERE coupon_id=101", (coupon_cent,))
    cur.execute("DELETE FROM coupon_spu WHERE coupon_id=101")
    cur.execute("INSERT INTO coupon_spu VALUES (101,%s)", (spu,))
    cur.execute("""UPDATE order_promotion_current
                   SET revision=revision+1, threshold_basis=%s, amount_cent=%s
                   WHERE promotion_id=1 AND revision=%s""", (basis, promotion_cent, expected))
    if cur.rowcount != 1:
        raise RuntimeError("bundle revision guard failed")
    return True


def publish(cfg, expected, **changes):
    with transaction(cfg) as cur:
        return publish_locked(cur, expected, **changes)


def selected(cur, cart, rule):
    return next((row for row in price(cur, QUOTE, 7, cart, *rule[1:]) if row[0] == 101), None)


def snapshot(cur, cart):
    # This function is only called inside one repeatable-read snapshot.
    cur.execute("SELECT revision FROM checkout_cart WHERE buyer_id=7 AND cart_id=%s", (cart,))
    cart_revision = cur.fetchone()[0]
    rule = promotion(cur)
    cur.execute("SELECT spu_id FROM coupon_spu WHERE coupon_id=101")
    return cart_revision, rule[0], cur.fetchone()[0], selected(cur, cart, rule)


def capture(cfg, cart):
    with preview_snapshot(cfg) as cur:
        return snapshot(cur, cart)


def run(config, _data):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION(), @@default_storage_engine")
        assert cur.fetchone() == ("8.0.46", "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        print("MySQL 8.0.46 InnoDB TCP/TLS; preview RR, publication/checkout RC")
        cur.execute("CREATE DATABASE coupon_promotion_bundle_lab")
    cfg = dict(config, database="coupon_promotion_bundle_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        for name in ("schema.sql", "redeem-schema.sql", "promotion-checkout-schema.sql"):
            for ddl in (HERE / name).read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
        cur.execute("INSERT INTO coupon_policy VALUES (101,'SPU',5000,1500)")
        cur.execute("INSERT INTO coupon_spu VALUES (101,11)")
        cur.execute("INSERT INTO buyer_coupon VALUES (7,101,NULL)")
        cur.execute("INSERT INTO checkout_cart (buyer_id,cart_id) VALUES (7,10),(7,11)")
        cur.executemany("INSERT INTO checkout_line VALUES (7,%s,%s,%s,%s,1,1)", [
            (10, 1, 11, 6000), (10, 2, 99, 5000), (11, 1, 11, 6000), (11, 2, 99, 5000)
        ])
        cur.execute("INSERT INTO order_promotion_current VALUES (1,1,%s,10000,2000)", (BEFORE,))

    old = (1, 1, 11, (101, 11000, 1500, 11000, 2000, 7500))
    replacement = dict(spu=99, coupon_cent=1000, basis=AFTER, promotion_cent=3000)
    latest = (1, 2, 99, (101, 11000, 1000, 10000, 3000, 7000))
    future = dict(spu=11, coupon_cent=800, basis=BEFORE, promotion_cent=1000)
    empty = (((101, None),), ())
    assert capture(cfg, 10) == old and state(cfg) == empty

    # A failed bundle publication leaves the old scope, basis and amounts intact.
    try:
        with transaction(cfg) as cur:
            assert publish_locked(cur, 1, **replacement)
            assert capture(cfg, 10) == old
            raise InjectedFailure("abort the complete publication")
    except InjectedFailure:
        pass
    assert capture(cfg, 10) == old

    with (closing(pymysql.connect(**cfg)) as db, db.cursor() as unguarded,
          preview_snapshot(cfg) as pinned, ThreadPoolExecutor(max_workers=1) as pool):
        # The negative control deliberately splits two reads across the admin commit.
        cached_promotion = promotion(unguarded)
        assert cached_promotion == (1, BEFORE, 10000, 2000)
        assert snapshot(pinned, 10) == old
        with transaction(cfg) as editor:
            assert publish_locked(editor, 1, **replacement)
            stale = pool.submit(place, cfg, 7, 10, 101, 1, 1)
            observed_wait(cfg, "order_promotion_current")
            assert capture(cfg, 10) == old and state(cfg) == empty
        assert stale.result(timeout=6) == ("promotion_quote_changed",)
        assert state(cfg) == empty
        mixed = selected(unguarded, 10, cached_promotion)
        assert mixed == (101, 11000, 1000, 11000, 2000, 8000), mixed
        assert snapshot(pinned, 10) == old
        assert capture(cfg, 10) == latest
    print("selected coupon: v1=7500; split read=8000 (no published version); v2=7000; stale order and redemption absent")

    checked, release = Event(), Event()

    def hold():
        checked.set()
        if not release.wait(12):
            raise RuntimeError("checkout race gate timed out")

    # Reverse the race: the checkout uses the complete v2, then the editor publishes v3.
    with ThreadPoolExecutor(max_workers=2) as pool:
        order = pool.submit(place, cfg, 7, 10, 101, 1, 2, before_insert=hold)
        try:
            assert checked.wait(5)
            pending = pool.submit(publish, cfg, 2, **future)
            observed_wait(cfg, "order_promotion_current")
            assert capture(cfg, 10) == latest and state(cfg) == empty
        finally:
            release.set()
        assert order.result(timeout=6) == ("created", AFTER, 11000, 1000, 3000, 7000)
        assert pending.result(timeout=6)
    final = (((101, 10),), ((10, 101, 1, 2, AFTER, 10000, 3000, 11000, 1000, 3000, 7000),))
    assert state(cfg) == final
    assert place(cfg, 7, 10, 101, 1, 2) == ("replay", AFTER, 11000, 1000, 3000, 7000)
    assert place(cfg, 7, 11, 101, 1, 2) == ("promotion_quote_changed",)
    assert place(cfg, 7, 10, None, 1, 2) == ("cart_already_submitted",)
    assert not publish(cfg, 2, **replacement)
    with preview_snapshot(cfg) as cur:
        assert promotion(cur) == (3, BEFORE, 10000, 1000)
        cur.execute("SELECT discount_cent, spu_id FROM coupon_policy JOIN coupon_spu USING(coupon_id)")
        assert cur.fetchone() == (800, 11)
    assert state(cfg) == final
    print("PASS: rolled-back bundle invisible; v2 order 7000, one redemption, v3 current, retry still 7000", final)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(value).resolve() for value in sys.argv[1:]), exercise=run)
