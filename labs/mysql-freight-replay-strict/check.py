from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from import_bill import INSERT, ImportConflict, apply_bill
from verify import execute, interrupt, main


def state(conn, statement):
    return execute(conn, "SELECT tracking_no, fee_cents FROM freight_line "
                         "WHERE statement_id=%s ORDER BY tracking_no", (statement,))


def rejected(fn, error):
    try:
        fn()
    except error as exc:
        return exc
    raise AssertionError("acceptance was unexpected")


def run(cfg, _data):
    with closing(pymysql.connect(**cfg)) as setup:
        execute(setup, "CREATE DATABASE fees")
    cfg = {**cfg, "database": "fees"}
    with closing(pymysql.connect(**cfg)) as conn, closing(pymysql.connect(**cfg)) as observer:
        execute(conn, Path(__file__).with_name("schema.sql").read_text())
        execute(conn, "SET SESSION sql_mode='STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'")
        print("MySQL", execute(conn, "SELECT VERSION(), @@sql_mode")[0])
        execute(conn, INSERT, ("negative", "000042", 1200))
        with conn.cursor() as cursor:
            cursor.execute(INSERT.replace("INSERT ", "INSERT IGNORE ", 1)
                           + ",(%s,%s,%s)", ("negative", "000042", 9999, "negative", "000099", "bad"))
            assert cursor.rowcount == 1
            cursor.execute("SHOW WARNINGS")
            codes = {row[1] for row in cursor.fetchall()}
            assert {1062, 1366} <= codes, codes
        bad = state(observer, "negative")
        assert bad == ((b"000042", 1200), (b"000099", 0)), bad
        err = rejected(lambda: execute(conn, INSERT, ("negative", "000100", "bad")), pymysql.MySQLError)
        assert err.args[0] == 1366
        print("IGNORE: duplicate 1062 plus invalid amount 1366 became warnings; stored rows", bad)

        assert apply_bill(conn, "live", [("000042", "1200")]) == (1, 0)
        baseline = ((b"000042", 1200),)
        rejected(lambda: apply_bill(conn, "live", [("000001", "0"), ("000099", "bad")]), ValueError)
        assert state(observer, "live") == baseline
        rejected(lambda: apply_bill(conn, "live", [("000001", "0"), ("000042", "9999")]), ImportConflict)
        assert state(observer, "live") == baseline
        correct = [("000042", "1200"), ("000099", "850"), ("000001", "0")]
        assert apply_bill(conn, "live", correct) == (2, 1)
        assert apply_bill(conn, "live", list(reversed(correct))) == (0, 3)
        final = state(observer, "live")
        assert final == ((b"000001", 0), (b"000042", 1200), (b"000099", 850)), final
        assert sum(row[1] for row in final) == 2050
        print("strict: bad group rejected before transaction and changed replay rolls back; corrected and replayed", final, "total=2050")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=run)
