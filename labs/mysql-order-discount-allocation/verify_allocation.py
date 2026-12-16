from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import interrupt, main


ALLOCATE = Path(__file__).with_name("allocation.sql").read_text(encoding="utf-8")


def sql(db, statement, args=()):
    with db.cursor() as cur:
        cur.execute(statement, args)
        return cur.fetchall()


def freeze(db, order_id, *, before_commit=lambda: None):
    db.begin()
    try:
        # In production the pricing, order commit and discount reservation
        # share the header protocol; drafts may only change under this lock.
        coupon, promo, frozen = sql(db, """
            SELECT coupon,promo,frozen FROM quote_header WHERE id=%s FOR UPDATE
        """, (order_id,))[0]
        if frozen:
            db.commit()
            return "REPLAY"
        gross, eligible = sql(db, """
            SELECT SUM(gross),SUM(IF(eligible,gross,0)) FROM quote_line WHERE order_id=%s
        """, (order_id,))[0]
        # This lab accepts only bounded, server-computed amounts, not client prices.
        if gross is None or not (0 <= eligible <= gross <= 1_000_000_000
                                and 0 <= coupon <= eligible and 0 <= promo <= gross-coupon):
            raise ValueError("invalid allocation budget")
        rows = sql(db, ALLOCATE, (order_id,))
        typed = [tuple(int(value) for value in row) for row in rows]
        if (sum(row[3] for row in typed) != coupon or sum(row[4] for row in typed) != promo
                or sum(row[5] for row in typed) != gross-coupon-promo
                or any((not row[2] and row[3]) or row[5] < 0 for row in typed)):
            raise AssertionError("allocation failed account equality")
        for line_id, gross, _, coupon_part, promo_part, paid in typed:
            sql(db, "INSERT INTO frozen_line VALUES (%s,%s,%s,%s,%s,%s)",
                (order_id,line_id,gross,coupon_part,promo_part,paid))
        sql(db, "UPDATE quote_header SET frozen=TRUE WHERE id=%s", (order_id,))
        before_commit()
        db.commit()
        return "FROZEN"
    except BaseException:
        db.rollback()
        raise


def run(cfg, _):
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(db, "CREATE DATABASE discount_lab")
        sql(db, "USE discount_lab")
        sql(db, """CREATE TABLE quote_header (
            id BIGINT PRIMARY KEY,coupon BIGINT NOT NULL,promo BIGINT NOT NULL,
            frozen BOOLEAN NOT NULL DEFAULT FALSE
        ) ENGINE=InnoDB""")
        sql(db, """CREATE TABLE quote_line (
            order_id BIGINT NOT NULL,line_id BIGINT NOT NULL,
            gross BIGINT NOT NULL CHECK(gross>=0),eligible BOOLEAN NOT NULL,
            PRIMARY KEY(order_id,line_id)
        ) ENGINE=InnoDB""")
        sql(db, """CREATE TABLE frozen_line (
            order_id BIGINT NOT NULL,line_id BIGINT NOT NULL,gross BIGINT NOT NULL,
            coupon_part BIGINT NOT NULL,promo_part BIGINT NOT NULL,paid BIGINT NOT NULL,
            PRIMARY KEY(order_id,line_id)
        ) ENGINE=InnoDB""")
        sql(db, "INSERT INTO quote_header VALUES (1,1,2,FALSE),(2,200,0,FALSE),(3,1,0,FALSE),(4,0,1,FALSE)")
        sql(db, """INSERT INTO quote_line VALUES
            (1,3,98,FALSE),(1,2,51,TRUE),(1,1,51,TRUE),
            (2,1,200,TRUE),(2,2,0,FALSE),
            (3,1,100,FALSE),
            (4,8,200,FALSE),(4,6,100,FALSE)
        """)

        class FailedWrite(Exception):
            pass

        def fail():
            raise FailedWrite()

        try:
            freeze(db, 1, before_commit=fail)
        except FailedWrite:
            pass
        else:
            raise AssertionError("expected rollback")
        assert sql(db, "SELECT COUNT(*) FROM frozen_line") == ((0,),)
        assert sql(db, "SELECT frozen FROM quote_header WHERE id=1") == ((0,),)

        assert freeze(db, 1) == "FROZEN"
        first = ((1,51,1,0,50),(2,51,0,1,50),(3,98,0,1,97))
        snapshot = """SELECT line_id,gross,coupon_part,promo_part,paid
                       FROM frozen_line WHERE order_id=%s ORDER BY line_id"""
        assert sql(db, snapshot, (1,)) == first
        assert sql(db, "SELECT SUM(gross),SUM(coupon_part),SUM(promo_part),SUM(paid) FROM frozen_line WHERE order_id=1") == ((200,1,2,197),)

        # A changing quote/catalog projection is not an input to historical refunds.
        sql(db, "UPDATE quote_line SET gross=333,eligible=FALSE WHERE order_id=1 AND line_id=1")
        assert freeze(db, 1) == "REPLAY"
        assert sql(db, snapshot, (1,)) == first
        assert sql(db, "SELECT paid FROM frozen_line WHERE order_id=1 AND line_id=1") == ((50,),)

        assert freeze(db, 2) == "FROZEN"
        assert sql(db, snapshot, (2,)) == ((1,200,200,0,0),(2,0,0,0,0))
        try:
            freeze(db, 3)
        except ValueError as err:
            assert str(err) == "invalid allocation budget"
        else:
            raise AssertionError("coupon without eligible base was accepted")
        assert sql(db, snapshot, (3,)) == ()
        assert freeze(db, 4) == "FROZEN"
        assert sql(db, snapshot, (4,)) == ((6,100,0,0,100),(8,200,0,1,199))
        print("MySQL 8.0.46 TLS: gross 200 - coupon 1 - promotion 2 = paid 197; "
              "frozen lines 50/50/97, ties by line id; rollback empty, replay unchanged; "
              "all-free and no-coupon bases verified, bad coupon budget blocked")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
