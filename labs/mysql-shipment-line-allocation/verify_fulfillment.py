"""Validate order-header fulfillment milestones from authoritative parcel facts."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import signal
import sys

import pymysql

from verify import interrupt, main

HERE = Path(__file__).resolve().parent
PROJECT = (HERE / "fulfillment-summary.sql").read_text()
T_LATER = datetime(2026, 12, 15, 4)
T_EARLIER = datetime(2026, 12, 15, 3)


def accept(cur, order, parcel, receipt, occurred):
    # Fixture adapter only: assumed authoritative normalized handoff input. The caller
    # supplies an open transaction and the domain freezes the parcel allocation after accept.
    key = (7, order, parcel)
    cur.execute("""SELECT phase FROM mall_parcel
                   WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s FOR UPDATE""", key)
    row = cur.fetchone()
    if row != ("WAYBILL_CREATED",):
        return "not_accepted"
    cur.execute("""SELECT receipt_id, occurred_at FROM physical_handoff
                   WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s FOR UPDATE""", key)
    previous = cur.fetchone()
    if previous is not None:
        return "replay" if previous == (receipt, occurred) else "conflict"
    try:
        cur.execute("INSERT INTO physical_handoff VALUES (%s,%s,%s,%s,%s)", (*key, receipt, occurred))
    except pymysql.err.IntegrityError as exc:
        if exc.args[0] == 1062:
            return "conflict"  # same authoritative receipt on a different parcel
        raise
    return "accepted"


def summary(cur, order, tenant=7):
    cur.execute(PROJECT, {"tenant": tenant, "order": order})
    return cur.fetchone()


def exercise(config, _):
    with closing(pymysql.connect(**config)) as db, db.cursor() as observer:
        observer.execute("SELECT VERSION()")
        print("MySQL", observer.fetchone()[0])
        observer.execute("CREATE DATABASE fulfillment")
        observer.execute("USE fulfillment")
        for path in ("schema.sql", "fulfillment-schema.sql"):
            for sql in (HERE / path).read_text().split(";"):
                if sql.strip():
                    observer.execute(sql)
        for tenant, order in ((7, 101), (7, 102), (8, 101)):
            observer.execute("INSERT INTO mall_order VALUES (%s,%s)", (tenant, order))
            # Same SKU on distinct original lines.
            observer.executemany("""INSERT INTO mall_line
                (tenant_id,order_id,line_id,sku_id,unit_cent,units,allocated)
                VALUES (%s,%s,%s,500,%s,%s,%s)""",
                [(tenant, order, 1, 100, 2, 2), (tenant, order, 2, 200, 1, 1)])
            if tenant == 7:
                observer.executemany("""INSERT INTO mall_parcel (tenant_id,order_id,parcel_id,phase)
                   VALUES (7,%s,%s,'WAYBILL_CREATED')""", [(order, 10), (order, 11)])
                observer.executemany("INSERT INTO parcel_line VALUES (7,%s,%s,%s,%s)",
                                     [(order, 10, 1, 2), (order, 11, 2, 1)])
        assert summary(observer, 101) == ("PENDING", 3, 0, 0, 3, None, None)
        partial = ("PARTIAL", 3, 2, 0, 1, T_LATER, None)
        with closing(pymysql.connect(**config)) as dbw, dbw.cursor() as worker:
            worker.execute("USE fulfillment")
            dbw.autocommit(False)
            assert accept(worker, 101, 10, b"physical-101-10", T_LATER) == "accepted"
            dbw.commit()
            assert accept(worker, 101, 10, b"physical-101-10", T_LATER) == "replay"
            assert accept(worker, 101, 10, b"physical-101-10", T_EARLIER) == "conflict"
            assert accept(worker, 101, 11, b"physical-101-10", T_EARLIER) == "conflict"
            dbw.commit()
            assert summary(observer, 101) == partial
            print("label + replay: 2 shipped, 1 pending, first known, not fully shipped")

            # A separate connection sees neither uncommitted handoff nor a rolled-back attempt.
            assert accept(worker, 101, 11, b"physical-101-11", T_EARLIER) == "accepted"
            assert summary(observer, 101) == partial
            dbw.rollback()
            assert summary(observer, 101) == partial
            assert accept(worker, 101, 11, b"physical-101-11", T_EARLIER) == "accepted"
            dbw.commit()
            assert summary(observer, 101) == ("FULL_SHIPPED", 3, 3, 0, 0, T_EARLIER, T_LATER)
            print("last received callback occurred earlier: first 03:00 UTC, all 04:00 UTC after commit")

            assert accept(worker, 102, 10, b"physical-102-10", T_LATER) == "accepted"
            dbw.commit()
            worker.execute("""UPDATE mall_parcel SET phase='CANCELLED'
                WHERE tenant_id=7 AND order_id=102 AND parcel_id=11""")
            worker.execute("""UPDATE mall_line SET allocated=0
                WHERE tenant_id=7 AND order_id=102 AND line_id=2""")
            dbw.commit()
            assert summary(observer, 102) == partial
            assert accept(worker, 102, 11, b"physical-102-11", T_EARLIER) == "not_accepted"
            dbw.rollback()
            worker.execute("INSERT INTO final_line_cancel VALUES (7,102,2,1)")
            dbw.commit()
            assert summary(observer, 102) == ("CLOSED_WITH_CANCELLATION", 3, 2, 1, 0, T_LATER, None)
            print("parcel-only cancellation still pending; order-line cancellation closes with 2 shipped, not 3")

            # Inject inconsistent facts: 2 shipped + 1 canceled on line 1,
            # 0 on line 2. Aggregate sums still look like an order of 3 resolved.
            worker.execute("UPDATE final_line_cancel SET line_id=1 WHERE tenant_id=7 AND order_id=102")
            dbw.commit()
            assert summary(observer, 102) == ("REVIEW", 3, None, None, None, None, None)
            assert summary(observer, 101, 8) == ("PENDING", 3, 0, 0, 3, None, None)
            assert summary(observer, 999) is None
            print("per-line excess withheld even when order totals balance; tenant boundary intact")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
