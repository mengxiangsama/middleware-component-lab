from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute, interrupt, main, tx


class InsufficientStock(ValueError):
    pass


GROUPED = """SELECT sku, SUM(qty) AS required
             FROM checkout_line WHERE order_id=%s GROUP BY sku ORDER BY sku"""
DEBIT = """UPDATE stock SET available=available-%s
           WHERE sku=%s AND active=1 AND available >= %s"""


def need(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def reserve(conn, order):
    # A confirmed version of checkout_line is immutable in this fixture.
    with tx(conn):
        current = execute(conn, "SELECT state FROM checkout WHERE order_id=%s FOR UPDATE", (order,))
        if current == (("RESERVED",),):
            return "REPLAY"
        if current != (("NEW",),):
            raise ValueError("not a reservable order")
        groups = execute(conn, GROUPED, (order,))
        if not groups:
            raise ValueError("empty checkout")
        with conn.cursor() as cursor:
            for sku, quantity in groups:
                if cursor.execute(DEBIT, (quantity, sku, quantity)) != 1:
                    raise InsufficientStock(sku)
        execute(conn, "UPDATE checkout SET state='RESERVED' WHERE order_id=%s", (order,))
        return "RESERVED"


def exercise(config, _):
    with closing(pymysql.connect(**config)) as w, closing(pymysql.connect(**config)) as r:
        execute(w, "CREATE DATABASE grouped_checkout")
        w.select_db("grouped_checkout")
        r.select_db("grouped_checkout")
        for sql in (
            """CREATE TABLE stock(sku VARCHAR(12) PRIMARY KEY, available INT UNSIGNED NOT NULL,
                       active BOOLEAN NOT NULL) ENGINE=InnoDB""",
            """CREATE TABLE checkout(order_id VARCHAR(12) PRIMARY KEY, state VARCHAR(12) NOT NULL)
                       ENGINE=InnoDB""",
            """CREATE TABLE checkout_line(order_id VARCHAR(12) NOT NULL,
                       line VARCHAR(12) NOT NULL, sku VARCHAR(12) NOT NULL,
                       qty INT NOT NULL CHECK (qty>0), cents INT NOT NULL,
                       PRIMARY KEY(order_id,line), FOREIGN KEY(order_id) REFERENCES checkout(order_id))
                       ENGINE=InnoDB""",
            "INSERT INTO stock VALUES ('A',5,1),('B',3,1)",
            "INSERT INTO checkout VALUES ('ok','NEW'),('short','NEW'),('unknown','NEW')",
            """INSERT INTO checkout_line VALUES
               ('ok','01','A',2,100),('ok','02','A',1,140),('ok','03','B',1,70),
               ('short','01','A',1,100),('short','02','B',4,70),
               ('unknown','01','A',1,100),('unknown','02','X',1,90)""",
        ):
            execute(w, sql)

        def stocks(c):
            return execute(c, "SELECT sku, available FROM stock ORDER BY sku")

        w.begin()
        try:
            execute(w, """UPDATE stock AS s JOIN checkout_line AS l ON l.sku=s.sku
                          SET s.available=s.available-l.qty WHERE l.order_id='ok'""")
            naive = stocks(w)
            if naive not in ((("A", 3), ("B", 2)), (("A", 4), ("B", 2))):
                raise AssertionError(naive)
        finally:
            w.rollback()
        need(stocks(r), (("A", 5), ("B", 3)))
        need(execute(w, GROUPED, ("ok",)), (("A", 3), ("B", 1)))
        need(reserve(w, "ok"), "RESERVED")
        need(reserve(w, "ok"), "REPLAY")
        expected = (("A", 2), ("B", 2))
        need(stocks(r), expected)
        for order, sku in (("short", "B"), ("unknown", "X")):
            try:
                reserve(w, order)
            except InsufficientStock as exc:
                need(exc.args, (sku,))
            else:
                raise AssertionError("partial order reserved")
            need(stocks(r), expected)
        need(execute(r, "SELECT order_id,state FROM checkout ORDER BY order_id"),
             (("ok", "RESERVED"), ("short", "NEW"), ("unknown", "NEW")))
        need(execute(r, "SELECT line,qty,cents FROM checkout_line WHERE order_id='ok' AND sku='A' ORDER BY line"),
             (("01", 2, 100), ("02", 1, 140)))
        print(f"direct JOIN A={naive[0][1]}; grouped A=2 B=2; replay no debit; shortage/missing SKU roll back; both priced lines preserved")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
