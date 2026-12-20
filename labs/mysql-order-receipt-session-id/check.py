from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import execute, interrupt, main, tx


def expect(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


class Conflict(ValueError):
    pass


INSERT = "INSERT INTO order_receipt(member_id, request_key, amount_cents) VALUES (%s,%s,%s)"


def submit(conn, member, key, amount):
    # AUTO_INCREMENT is server-assigned, and uq_request is the only possible
    # business-key collision on this insert. Do not generalize this to other keys.
    with tx(conn):
        execute(conn, INSERT + " ON DUPLICATE KEY UPDATE order_id = order_id",
                (member, key, amount))
        [(order_id, saved_amount)] = execute(conn, """
           SELECT order_id, amount_cents FROM order_receipt
           WHERE member_id = %s AND request_key = %s FOR UPDATE
        """, (member, key))
        if saved_amount != amount:
            raise Conflict(key)
    return order_id


def exercise(config, *_):
    with (
        closing(pymysql.connect(**dict(config, autocommit=True))) as reused,
        closing(pymysql.connect(**dict(config, autocommit=True))) as other,
    ):
        execute(reused, "CREATE DATABASE receipt_lab")
        for conn in (reused, other):
            execute(conn, "USE receipt_lab")
        execute(reused, Path(__file__).with_name("schema.sql").read_text())
        first = submit(reused, 10, b"A", 1200)
        second = submit(other, 20, b"B", 2400)
        expect(first != second, True)

        expect(execute(reused, "SELECT LAST_INSERT_ID()"), ((first,),))
        with reused.cursor() as cur:
            expect(cur.execute(INSERT.replace("INSERT", "INSERT IGNORE", 1),
                               (20, b"B", 2400)), 0)
        expect(execute(reused, "SELECT LAST_INSERT_ID()"), ((first,),))
        print(f"unsafe B replay returned A={first}, while B={second}")

        expect(submit(reused, 20, b"B", 2400), second)
        try:
            submit(reused, 20, b"B", 2401)
        except Conflict:
            pass
        else:
            raise AssertionError("same request accepted different amount")
        expect(submit(other, 20, b"B", 2400), second)
        third = submit(reused, 10, b"B", 3600)
        expect(len({first, second, third}), 3)
        expect(execute(other, """
            SELECT order_id, member_id, request_key, amount_cents
            FROM order_receipt ORDER BY member_id, request_key
        """), ((first, 10, b"A", 1200), (third, 10, b"B", 3600), (second, 20, b"B", 2400)))
        print("scoped replay returns B; changed amount rejected; same key under another member inserts once")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
