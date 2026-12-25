"""Run from the lab directory or via verify.sh --times."""
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from net_rolling import report
from timed_report import DDL, timed_report
from verify_rolling import day, load
from verify_net_rolling import refunds


def check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def setup(db):
    load(db, [("a", day(1), "app", "A", 100), ("b", day(2), "app", "B", 200)],
         [("a", day(1), "app", "A", 100), ("b", day(2), "app", "B", 200)],
         [(day(i), int(i <= 2)) for i in range(1, 9)])
    refunds(db, [("r1", "a", day(1), 60), ("r2", "a", day(1), 40), ("r3", "b", day(8), 200)],
            [("r1", "a", day(1), 60), ("r2", "a", day(1), 40), ("r3", "b", day(8), 200)],
            [(day(i), {1: 2, 8: 1}.get(i, 0)) for i in range(1, 9)])
    db.execute(DDL)
    db.execute("INSERT INTO payment_clock VALUES ('a', '2026-12-01 10:00:00')")
    db.execute("""INSERT INTO refund_clock VALUES ('r1', '2026-12-01 09:59:59.999999'),
                ('r2', '2026-12-01 11:00:00')""")


def held(db, ids):
    first, second = timed_report(db, day(7), day(8))
    check(first[4:7], (2, 300, 2))
    check(first[9:], (None,) * 5 + (ids,))
    check(second[9:], (0, 0, 0, 0, 0, []))


def cross_day(db):
    def review():
        row = timed_report(db, day(7), day(7), day(8), include_cross_day=True)[0]
        check(row[4:7], (2, 300, 2))
        return row[9:]

    released = (0, 0, 0, 0, 0, [])
    pending = (None,) * 5 + (["r3"],)
    check(review(), pending)
    db.execute("INSERT INTO payment_clock VALUES ('b', '2026-12-02 10:00:00')")
    check(review(), pending)
    db.execute("INSERT INTO refund_clock VALUES ('r3', '2026-12-01 01:00:00')")
    check(timed_report(db, day(7), day(7), day(8))[0][9:], released)
    check(review(), pending)
    first, second = timed_report(db, day(7), day(8), include_cross_day=True)
    check(first[9:], (1, 200, 1, 0, 0, []))
    check(second[9:], pending)
    print("Dec 7 buyers=1; Dec 8 and reviewed Dec 7 held for r3; gross unchanged")

    db.execute("UPDATE refund_clock SET refunded_at='2026-12-08 00:00:00' WHERE refund_id='r3'")
    check(review(), released)
    db.execute("BEGIN")
    db.execute("UPDATE payment_clock SET paid_at='2026-12-03 10:00:00' WHERE order_id='b'")
    check(review(), pending)
    db.rollback()
    check(review(), released)
    print("cross-day clocks corrected: reviewed buyers=0; wrong payment day held; rollback OK")


def verify(path):
    with duckdb.connect(str(path)) as db:
        setup(db)
        check(report(db, day(7), day(7))[0][9:], (1, 200, 1, 0, 0))
        held(db, ["r1"])
        print("day-only buyers=1; early r1: gross buyers=2, net held; next window buyers=0")
        for fault, ids in [
            ("DELETE FROM payment_clock", ["r1", "r2"]),
            ("DELETE FROM refund_clock", ["r1", "r2"]),
            ("UPDATE refund_clock SET refunded_at='2026-12-01 10:00:00' WHERE refund_id='r1'", ["r1"]),
            ("UPDATE refund_clock SET refunded_at='2026-12-02 11:00:00'", ["r1", "r2"]),
            ("UPDATE payment_clock SET paid_at='2026-11-30 10:00:00'", ["r1", "r2"]),
        ]:
            db.execute("BEGIN")
            db.execute(fault)
            held(db, ids)
            db.rollback()
        held(db, ["r1"])
        print("missing payment/refund clocks, tie and both date mismatches held; rollback OK")
        db.execute("BEGIN")
        with duckdb.connect(str(path)) as writer:
            held(db, ["r1"])
            writer.execute("UPDATE refund_clock SET refunded_at='2026-12-01 10:00:00.000001' WHERE refund_id='r1'")
            held(db, ["r1"])
        db.commit()
        corrected = timed_report(db, day(7), day(7))
        check(corrected[0][9:], (1, 200, 1, 0, 0, []))
        check(timed_report(db, day(7), day(7), day(8))[0][9:], (0, 0, 0, 0, 0, []))
        db.execute("BEGIN")
        db.execute("DELETE FROM refund_day_seal WHERE refund_day='2026-12-03'")
        row = timed_report(db, day(7), day(7))[0]
        check(row[3], [day(3)])
        check(row[9:], (None,) * 5 + ([],))
        db.rollback()
        cross_day(db)
    with duckdb.connect(str(path), read_only=True) as db:
        check(timed_report(db, day(7), day(7)), corrected)
        check(timed_report(db, day(7), day(7), day(8), include_cross_day=True)[0][9:],
              (0, 0, 0, 0, 0, []))
    print("snapshot held; corrected +1us: buyers=1, reviewed Dec 8=0; seal guard and reopen OK")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="net-time-") as folder:
        verify(Path(folder) / "report.duckdb")
