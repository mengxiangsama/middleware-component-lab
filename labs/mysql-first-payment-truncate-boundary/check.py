from contextlib import closing
from pathlib import Path
import signal
import sys
import pymysql

from verify import execute, interrupt, main


DAY = "2026-12-01"
OTHER_DAY = "2026-12-02"


def require(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def read(conn, day):
    return execute(conn, "SELECT channel, people FROM report WHERE day_on=%s ORDER BY channel", (day,))


def receipts(conn):
    return execute(conn, "SELECT run_id, state FROM receipt ORDER BY run_id")


def expect_duplicate(conn, statement):
    try:
        execute(conn, statement)
    except pymysql.err.IntegrityError as ex:
        require(ex.args[0], 1062)
    else:
        raise AssertionError("duplicate unexpectedly inserted")


def run(config, _):
    prior = (("mall", 1), ("draw", 2))
    # Readers check the committed report through a separate connection.
    with closing(pymysql.connect(**config)) as w, closing(pymysql.connect(**config)) as r:
        execute(w, "CREATE DATABASE firstpay")
        w.select_db("firstpay")
        r.select_db("firstpay")
        execute(w, """CREATE TABLE report(
            day_on DATE NOT NULL, channel VARCHAR(12) NOT NULL, people INT UNSIGNED NOT NULL,
            PRIMARY KEY(day_on, channel)
        ) ENGINE=InnoDB""")
        execute(w, """CREATE TABLE receipt(
            run_id VARCHAR(30) PRIMARY KEY, state VARCHAR(12) NOT NULL
        ) ENGINE=InnoDB""")
        execute(w, """CREATE TABLE staging(
            revision INT NOT NULL, day_on DATE NOT NULL,
            channel VARCHAR(12) NOT NULL, people INT UNSIGNED NOT NULL
        ) ENGINE=InnoDB""")
        execute(w, """INSERT INTO staging VALUES
            (2,'2026-12-01','mall',0),(2,'2026-12-01','mall',9),
            (3,'2026-12-01','mall',0),(3,'2026-12-01','draw',3)""")

        def seed():
            for channel, n in prior:
                execute(w, "INSERT INTO report VALUES (%s,%s,%s)", (DAY, channel, n))
            execute(w, "INSERT INTO report VALUES (%s,'mall',9)", (OTHER_DAY,))

        seed()
        before = (("draw", 2), ("mall", 1))
        require(read(r, DAY), before)
        w.begin()
        execute(w, "INSERT INTO receipt VALUES ('wrong','STARTED')")
        execute(w, "TRUNCATE TABLE report")
        require(receipts(r), (("wrong", "STARTED"),))
        require(read(r, DAY), ())
        expect_duplicate(w, "INSERT INTO report SELECT day_on,channel,people FROM staging WHERE revision=2")
        w.rollback()
        require(read(r, DAY), ())
        require(read(r, OTHER_DAY), ())
        print("TRUNCATE: failed rebuild left both dates empty and STARTED committed")

        # Reset only the synthetic control; production would recover from a verified backup.
        seed()
        execute(w, "DELETE FROM receipt WHERE run_id='wrong'")
        insert = """INSERT INTO report (day_on,channel,people)
            SELECT day_on,channel,people FROM staging WHERE revision=%s AND day_on=%s"""

        def replace(revision, run_id, malformed=False):
            w.begin()
            try:
                execute(w, "INSERT INTO receipt VALUES (%s,'STARTED')", (run_id,))
                execute(w, "DELETE FROM report WHERE day_on=%s", (DAY,))
                require(read(r, DAY), before)
                require(read(r, OTHER_DAY), (("mall", 9),))
                require(receipts(r), ())
                execute(w, insert, (revision, DAY))
                if malformed:
                    raise AssertionError("bad staging unexpectedly inserted")
                require(read(w, DAY), (("draw", 3), ("mall", 0)))
                require(read(r, DAY), before)
                execute(w, "UPDATE receipt SET state='COMPLETE' WHERE run_id=%s", (run_id,))
                w.commit()
            except BaseException:
                w.rollback()
                raise

        try:
            replace(2, "rollback", malformed=True)
        except pymysql.err.IntegrityError as ex:
            require(ex.args[0], 1062)
        require(read(r, DAY), before)
        require(read(r, OTHER_DAY), (("mall", 9),))
        require(receipts(r), ())
        replace(3, "approved")
        require(read(r, DAY), (("draw", 3), ("mall", 0)))
        require(read(r, OTHER_DAY), (("mall", 9),))
        require(receipts(r), (("approved", "COMPLETE"),))
        print("InnoDB DML: before commit draw=2/mall=1; bad stage preserves both; approved draw=3/mall=0; adjacent day=9")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
