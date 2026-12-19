from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute, interrupt, main, tx


class MissingRate(ValueError):
    pass


class PaymentConflict(ValueError):
    pass


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def settle(conn, payment, merchant, cents):
    # Sequential teaching fixture: use the existing settlement lab for rival writers.
    with tx(conn):
        seen = execute(conn, "SELECT merchant,cents,bps,credit FROM decision WHERE payment=%s", (payment,))
        if seen:
            if seen[0][:2] != (merchant, cents):
                raise PaymentConflict(payment)
            return seen[0][2:]
        result = execute(conn, "SELECT bps FROM rates WHERE merchant=%s", (merchant,))
        if len(result) != 1:
            raise MissingRate(merchant)
        rate = result[0][0]
        credit = cents * rate // 10_000
        execute(conn, "INSERT INTO decision VALUES (%s,%s,%s,%s,%s)",
                (payment, merchant, cents, rate, credit))
        if credit > 0:
            execute(conn, "INSERT INTO pending_credit VALUES (%s,%s)", (payment, credit))
        return rate, credit


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as c, closing(pymysql.connect(**cfg)) as reader:
        execute(c, "CREATE DATABASE rate_example")
        c.select_db("rate_example")
        reader.select_db("rate_example")
        for ddl in (
            """CREATE TABLE rates(merchant VARCHAR(20) PRIMARY KEY,
                  bps INT NOT NULL CHECK (bps BETWEEN 0 AND 10000)) ENGINE=InnoDB""",
            """CREATE TABLE decision(payment VARCHAR(20) PRIMARY KEY, merchant VARCHAR(20) NOT NULL,
                  cents INT NOT NULL,bps INT NOT NULL,credit INT NOT NULL) ENGINE=InnoDB""",
            """CREATE TABLE pending_credit(payment VARCHAR(20) PRIMARY KEY, credit INT NOT NULL)
                  ENGINE=InnoDB""",
            """CREATE TABLE wrong_credit(payment VARCHAR(20) PRIMARY KEY, credit INT NOT NULL)
                  ENGINE=InnoDB""",
        ):
            execute(c, ddl)
        execute(c, "INSERT INTO rates VALUES ('A',200),('C',0)")
        connection = execute(c, "SELECT CONNECTION_ID()")
        execute(c, "SELECT bps INTO @rate FROM rates WHERE merchant='A'")
        check(execute(c, "SELECT @rate"), ((200,),))
        execute(c, "SELECT bps INTO @rate FROM rates WHERE merchant='B'")
        check(execute(c, "SHOW WARNINGS")[0][:2], ("Warning", 1329))
        check(execute(c, "SELECT @rate"), ((200,),))
        execute(c, "INSERT INTO wrong_credit VALUES ('B-1', FLOOR(10000*@rate/10000))")
        check(execute(reader, "SELECT * FROM wrong_credit"), (("B-1", 200),))
        execute(c, "SET @rate = (SELECT bps FROM rates WHERE merchant='B')")
        check(execute(c, "SELECT @rate"), ((None,),))
        print("same connection: SELECT INTO warning 1329 leaves 200 bps; scalar SET clears on absence")

        check(settle(c, "A-1", "A", 10000), (200, 200))
        try:
            settle(c, "B-1", "B", 10000)
        except MissingRate:
            pass
        else:
            raise AssertionError("missing rate accepted")
        check(execute(reader, "SELECT payment FROM decision ORDER BY payment"), (("A-1",),))
        check(settle(c, "C-1", "C", 10000), (0, 0))
        execute(c, "UPDATE rates SET bps=500 WHERE merchant='A'")
        check(settle(c, "A-1", "A", 10000), (200, 200))
        try:
            settle(c, "A-1", "A", 15000)
        except PaymentConflict:
            pass
        else:
            raise AssertionError("mutated replay accepted")
        check(execute(reader, "SELECT payment,bps,credit FROM decision ORDER BY payment"),
              (("A-1", 200, 200), ("C-1", 0, 0)))
        check(execute(reader, "SELECT * FROM pending_credit"), (("A-1", 200),))
        check(execute(c, "SELECT CONNECTION_ID()"), connection)
        print("strict path: A one 200-cent pending credit; B no receipt; C explicit zero; changed replay rejected")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
