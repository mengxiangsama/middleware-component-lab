"""Check planned warehouse shifts against durable MySQL receipts."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import importlib.util
import signal
import sys

import pymysql

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "mysql_fixture", HERE.parent / "mysql-commission-settlement" / "verify.py")
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

EARLY = datetime(2026, 12, 15, 0)
LATE = EARLY + timedelta(hours=1)
NEXT = LATE + timedelta(hours=1)
GRACE = timedelta(minutes=20)
CHECK = LATE + GRACE
COVERAGE = (HERE / "coverage.sql").read_text()


def coverage(cur, check=CHECK):
    cur.execute(COVERAGE, dict(window_start=EARLY, window_end=NEXT+timedelta(hours=1),
                               checked_at=check))
    return {(warehouse, start): (status, count)
            for warehouse, start, status, count, _due, _revision in cur.fetchall()}


def publish(cur, key, unmatched):
    try:
        cur.execute("""INSERT INTO shift_receipt
                      (warehouse, shift_start, input_revision, unmatched_count)
                      VALUES (%s, %s, %s, %s)""", (*key, unmatched))
        return "created"
    except pymysql.err.IntegrityError as exc:
        if exc.args[0] != 1062:
            raise
        cur.execute("""SELECT input_revision, unmatched_count FROM shift_receipt
                      WHERE warehouse=%s AND shift_start=%s FOR SHARE""", key[:2])
        return "replay" if cur.fetchone() == (key[2], unmatched) else "conflict"


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as check:
        check.execute("SELECT VERSION()")
        print("MySQL", check.fetchone()[0])
        check.execute("CREATE DATABASE shift_ledger")
        check.execute("USE shift_ledger")
        for stmt in (HERE / "schema.sql").read_text().split(";"):
            if stmt.strip():
                check.execute(stmt)
        for w, start, revision in (("east", EARLY, 21), ("east", LATE, 22),
                                   ("east", NEXT, 23), ("west", EARLY, 31),
                                   ("west", LATE, 32)):
            check.execute("INSERT INTO shift_plan VALUES (%s, %s, %s, %s)",
                          (w, start, start+GRACE, revision))
        with closing(pymysql.connect(**cfg)) as worker, worker.cursor() as out:
            out.execute("USE shift_ledger")
            worker.autocommit(False)
            assert publish(out, ("east", LATE, 22), 0) == "created"
            assert publish(out, ("west", EARLY, 31), 0) == "created"
            assert publish(out, ("west", LATE, 32), 0) == "created"
            worker.commit()
            check.execute("SELECT MAX(shift_start), SUM(unmatched_count) FROM shift_receipt WHERE warehouse='east'")
            assert check.fetchone() == (LATE, 0)
            before = coverage(check)
            assert before == {("east", EARLY): ("OVERDUE_NO_RECEIPT", None),
                              ("east", LATE): ("REPORTED", 0),
                              ("east", NEXT): ("PENDING", None),
                              ("west", EARLY): ("REPORTED", 0),
                              ("west", LATE): ("REPORTED", 0)}
            print("East latest is zero but older shift receipt is missing; West both shifts reported")
            assert coverage(check, EARLY+GRACE-timedelta(microseconds=1))[("east", EARLY)] == ("PENDING", None)
            assert coverage(check, EARLY+GRACE)[("east", EARLY)] == ("OVERDUE_NO_RECEIPT", None)
            for key in (("east", EARLY, 22), ("unplanned", EARLY, 21)):
                try:
                    publish(out, key, 0)
                except pymysql.err.IntegrityError as exc:
                    assert exc.args[0] == 1452
                    worker.rollback()
                else:
                    raise AssertionError("unplanned receipt accepted")
            first = ("east", EARLY, 21)
            assert publish(out, first, 7) == "created"
            assert coverage(check) == before
            worker.rollback()
            assert coverage(check) == before
            print("wrong revision/unplanned key rejected; uncommitted and rolled-back result remain missing")
            assert publish(out, first, 0) == "created"
            worker.commit()
            assert publish(out, first, 0) == "replay"
            assert publish(out, first, 9) == "conflict"
            worker.commit()
            recovered = coverage(check)
            assert recovered == before | {("east", EARLY): ("REPORTED", 0)}
            assert [key for key, row in recovered.items() if row[0] == "OVERDUE_NO_RECEIPT"] == []
            check.execute("SELECT COUNT(*) FROM shift_receipt")
            assert check.fetchone() == (4,)
            print("backfill original shift changes missing to real zero; retry unchanged, different count conflicts")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture.interrupt)
    fixture.main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
