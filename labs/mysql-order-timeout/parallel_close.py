"""Competing same-database scanners, no external payment or MQ."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from run_lab import (CUTOFF, HERE, attempt_close, attempt_payment, read, state)
from verify import interrupt, main, tx

CLAIM = (HERE / "parallel-claim.sql").read_text()


def claim(db, cutoff):
    rows = read(db, CLAIM, (cutoff,))
    return rows[0][0] if rows else None


def close_next(db, cutoff):
    # No acknowledgement or cursor is persisted. Commit the order and stock together.
    with tx(db):
        oid = claim(db, cutoff)
        if oid is None:
            return None
        if not attempt_close(db, oid, cutoff):
            raise RuntimeError("locked candidate changed inside the transaction")
        return oid


def run(config, _data):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        cur.execute("CREATE DATABASE parallel_timeout")
    config = dict(config, database="parallel_timeout")
    with (closing(pymysql.connect(**config)) as a,
          closing(pymysql.connect(**config)) as b,
          closing(pymysql.connect(**config)) as pay,
          closing(pymysql.connect(**config)) as observer,
          closing(pymysql.connect(**config)) as stock):
        with observer.cursor() as cur:
            for ddl in (HERE / "schema.sql").read_text().split(";"):
                if ddl.strip():
                    cur.execute(ddl)
            for oid, due in ((1, 1700), (2, 1750), (3, 1800), (4, 1800), (5, 1801), (6, 1800)):
                cur.execute("INSERT INTO shop_order VALUES (%s,'PENDING',%s)", (oid, due))
                cur.executemany("INSERT INTO sku_stock VALUES (%s,%s)", [(oid*10+1, 7), (oid*10+2, 11)])
                cur.executemany("INSERT INTO reservation(order_id,sku_id,quantity) VALUES (%s,%s,%s)",
                                [(oid, oid*10+1, 3), (oid, oid*10+2, 4)])
        for db in (a, b):
            read(db, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
            read(db, "SET SESSION innodb_lock_wait_timeout=1")
        pending = ("PENDING", ((0, 7), (0, 11)))
        closed = ("CLOSED", ((1, 10), (1, 15)))

        pay.begin()
        # The payment route holds orders 1 and 2. Only 2 will be paid.
        assert read(pay, "SELECT id FROM shop_order WHERE id=1 FOR UPDATE") == ((1,),)
        assert attempt_payment(pay, 2, 1749)
        with tx(a):
            assert claim(a, CUTOFF) == 3
            assert close_next(b, CUTOFF) == 4
            assert attempt_close(a, 3, CUTOFF)
            assert state(observer, 3) == pending
        assert state(observer, 3) == state(observer, 4) == closed

        # A downstream SKU lock is not an order-row lock: 1205 must undo all business writes.
        stock.begin()
        assert read(stock, "SELECT sku_id FROM sku_stock WHERE sku_id=62 FOR UPDATE") == ((62,),)
        try:
            close_next(b, CUTOFF)
        except pymysql.err.OperationalError as e:
            assert e.args[0] == 1205, e
        else:
            raise AssertionError("stock lock unexpectedly skipped")
        assert state(observer, 6) == pending
        stock.rollback()
        assert close_next(b, CUTOFF) == 6
        assert close_next(b, CUTOFF) is None
        assert state(observer, 1) == state(observer, 2) == pending
        pay.commit()

        # Empty claim was not proof of completion. Next poll starts from the earliest due row.
        assert close_next(a, CUTOFF) == 1
        assert close_next(a, CUTOFF) is None and close_next(b, CUTOFF) is None
        assert state(observer, 1) == state(observer, 6) == closed
        assert state(observer, 2) == ("PAID", pending[1])
        assert state(observer, 5) == pending
        print("MySQL 8.0.46/InnoDB: workers claimed 3 and 4 while payment locked 1 and 2; "
              "SKU 62 caused 1205, order 6 rolled back to PENDING 7/11, then CLOSED 10/15; "
              "empty claim then next poll closed 1 after payment released it; "
              "paid 2 and not-due 5 stayed unchanged; no second release")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=run)
