from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute, interrupt, main, tx


def expect(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


class StaleQuote(ValueError):
    pass


def header(conn):
    return execute(conn, "SELECT rev FROM price_rule WHERE sku=41 FOR SHARE")[0][0]


def confirm(conn, quote_id, approved_rev, approved_cents):
    # Caller owns the transaction. Publishers also lock price_rule first.
    rev = header(conn)
    if rev != approved_rev:
        raise StaleQuote("refresh quote version")
    price = execute(conn, "SELECT cents FROM price_value WHERE sku=41 FOR SHARE")[0][0]
    if price != approved_cents:
        raise StaleQuote("refresh quote amount")
    execute(conn, "INSERT INTO confirmed_quote VALUES (%s,41,%s,%s)",
            (quote_id, rev, price))


def exercise(config, *_):
    with (
        closing(pymysql.connect(**dict(config, autocommit=True))) as reader,
        closing(pymysql.connect(**dict(config, autocommit=True))) as writer,
    ):
        execute(reader, "CREATE DATABASE sku_read_view")
        for conn in (reader, writer):
            execute(conn, "USE sku_read_view")
        execute(reader, "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        for statement in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if statement.strip():
                execute(reader, statement)
        with tx(writer):
            execute(writer, "INSERT INTO price_rule VALUES (41,1)")
            execute(writer, "INSERT INTO price_value VALUES (41,1200)")

        with tx(reader):
            expect(execute(reader, "SELECT rev FROM price_rule WHERE sku=41"), ((1,),))
            expect(execute(reader, "SELECT cents FROM price_value WHERE sku=41"), ((1200,),))
            with tx(writer):
                execute(writer, "UPDATE price_rule SET rev=2 WHERE sku=41")
                execute(writer, "UPDATE price_value SET cents=1500 WHERE sku=41")
            mixed = (header(reader), execute(reader, "SELECT cents FROM price_value WHERE sku=41")[0][0])
            expect(mixed, (2, 1200))
            print(f"mixed read view: version={mixed[0]}, cents={mixed[1]}")
            for version, amount in ((1, 1200), (2, 1200)):
                try:
                    confirm(reader, 10, version, amount)
                except StaleQuote:
                    pass
                else:
                    raise AssertionError("stale confirmation accepted")
            expect(execute(writer, "SELECT COUNT(*) FROM confirmed_quote"), ((0,),))
            confirm(reader, 11, 2, 1500)

        expect(execute(writer, "SELECT quote_id, rev, cents FROM confirmed_quote"), ((11, 2, 1500),))
        print("old version and mixed amount rejected; only v2 / 1500 committed")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
