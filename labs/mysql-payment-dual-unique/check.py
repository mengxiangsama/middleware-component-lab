from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute, interrupt, main, tx


class Conflict(ValueError):
    pass


def expect(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")


def capture(c, shop, order, trade, cents):
    # Already verified canonical input; one linked order and one channel trade.
    with tx(c):
        try:
            execute(c, "INSERT INTO payment VALUES (%s,%s,%s,%s,'PAID')",
                    (shop, order, trade, cents))
        except pymysql.err.IntegrityError as exc:
            if exc.args[0] != 1062:
                raise
            hits = execute(c, """SELECT order_key,trade_key,cents,state FROM payment
                                 WHERE shop=%s AND (order_key=%s OR trade_key=%s)
                                 FOR UPDATE""", (shop, order, trade))
            if hits == ((order, trade, cents, "PAID"),):
                return "REPLAY"
            raise Conflict("order and trade do not identify one identical completed payment") from exc
        execute(c, "INSERT INTO fulfillment VALUES (%s,%s)", (shop, order))
        return "CREATED"


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as w, closing(pymysql.connect(**cfg)) as r:
        execute(w, "CREATE DATABASE double_identity")
        w.select_db("double_identity")
        r.select_db("double_identity")
        execute(w, """CREATE TABLE payment(
                       shop VARCHAR(12) NOT NULL,order_key VARCHAR(12) NOT NULL,
                       trade_key VARCHAR(12) NOT NULL,cents INT UNSIGNED NOT NULL,state VARCHAR(12) NOT NULL,
                       PRIMARY KEY(shop,order_key),UNIQUE(shop,trade_key)) ENGINE=InnoDB""")
        execute(w, """CREATE TABLE fulfillment(shop VARCHAR(12) NOT NULL,order_key VARCHAR(12) NOT NULL,
                       PRIMARY KEY(shop,order_key)) ENGINE=InnoDB""")
        execute(w, """INSERT INTO payment VALUES
                    ('M','O1','T1',1200,'AUTHORIZED'),('M','O2','T2',1700,'AUTHORIZED')""")

        def states(c):
            return execute(c, "SELECT order_key,trade_key,state FROM payment WHERE shop='M' ORDER BY order_key")

        baseline = (("O1", "T1", "AUTHORIZED"), ("O2", "T2", "AUTHORIZED"))
        w.begin()
        try:
            execute(w, """INSERT INTO payment VALUES ('M','O1','T2',1200,'PAID')
                         ON DUPLICATE KEY UPDATE state='PAID'""")
            unsafe = states(w)
            expect(sum(row[2] == "PAID" for row in unsafe), 1)
            if unsafe == baseline:
                raise AssertionError("expected a wrong order to advance")
        finally:
            w.rollback()
        expect(states(r), baseline)
        for order, trade, cents in (("O1", "T2", 1200), ("O1", "T9", 1200), ("O9", "T2", 1700)):
            try:
                capture(w, "M", order, trade, cents)
            except Conflict:
                pass
            else:
                raise AssertionError("identity conflict accepted")
            expect(states(r), baseline)
            expect(execute(r, "SELECT * FROM fulfillment"), ())
        expect(capture(w, "M", "O3", "T3", 2000), "CREATED")
        expect(capture(w, "M", "O3", "T3", 2000), "REPLAY")
        try:
            capture(w, "M", "O3", "T3", 2001)
        except Conflict:
            pass
        else:
            raise AssertionError("changed amount replay accepted")
        expect(states(r), baseline + (("O3", "T3", "PAID"),))
        expect(execute(r, "SELECT * FROM fulfillment"), (("M", "O3"),))
        print(f"upsert wrongly advances {next(x[0] for x in unsafe if x[2] == 'PAID')}; "
              "strict conflict leaves both untouched; O3 creates exactly one fulfillment")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(a).resolve() for a in sys.argv[1:]), exercise=exercise)
