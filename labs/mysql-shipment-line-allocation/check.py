"""Order-line allocation, not carrier calls or recognition of sales."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from verify import execute as sql, interrupt, main, tx
from lifecycle import check_lifecycle
from handoff_http import check_handoff_http


HERE = Path(__file__).resolve().parent


class Rejected(ValueError):
    pass


def apply(conn, tenant, order, parcel, request, lines, *, before_lock=None, staged=None):
    """The caller provides authenticated scope and a pre-authorized fulfillment."""
    if not isinstance(request, bytes) or not 0 < len(request) <= 64 or not lines:
        raise Rejected("request key and allocations required")
    lines = tuple(sorted(lines))
    if (len({line for line, _ in lines}) != len(lines)
            or any(not isinstance(qty, int) or not 0 < qty <= 4294967295 for _, qty in lines)):
        raise Rejected("positive quantity and one row per line required")
    scope = (tenant, order, parcel)
    with tx(conn):
        available = sql(conn, """SELECT request_id,phase FROM mall_parcel
                              WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s FOR UPDATE""", scope)
        if not available:
            raise Rejected("parcel outside scope or unknown")
        if available[0][0] is not None:
            stored = sql(conn, """SELECT line_id,qty FROM parcel_line
                                 WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s
                                 ORDER BY line_id FOR UPDATE""", scope)
            if available[0][0] == request and stored == lines:
                return "CANCELLED" if available[0][1] == "CANCELLED" else "REPLAY"
            raise Rejected("parcel already assigned with different request or lines")
        if available[0][1] != "PRE_HANDOFF":
            raise Rejected("parcel cannot be assigned in this phase")
        try:
            sql(conn, """UPDATE mall_parcel SET request_id=%s
                         WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s""", (request,) + scope)
        except pymysql.err.IntegrityError as error:
            if error.args[0] == 1062:
                raise Rejected("request ID already belongs to another parcel") from error
            raise
        if before_lock:
            before_lock(sql(conn, "SELECT CONNECTION_ID()")[0][0])
        for line, qty in lines:
            with conn.cursor() as cursor:
                affected = cursor.execute("""
                    UPDATE mall_line SET allocated=allocated+%s
                    WHERE tenant_id=%s AND order_id=%s AND line_id=%s AND allocated+%s<=units
                """, (qty, tenant, order, line, qty))
            if affected != 1:
                raise Rejected("line outside scope or insufficient remaining units")
            sql(conn, "INSERT INTO parcel_line VALUES (%s,%s,%s,%s,%s)", scope + (line, qty))
        if staged:
            staged()
    return "ALLOCATED"


def reject(operation, contains):
    try:
        operation()
    except Rejected as error:
        assert contains in str(error), error
    else:
        raise AssertionError("unexpected acceptance")


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE ship_lines")
    cfg = dict(cfg, database="ship_lines")
    with closing(pymysql.connect(**cfg)) as a, closing(pymysql.connect(**cfg)) as observer:
        for statement in filter(str.strip, (HERE / "schema.sql").read_text().split(";")):
            sql(a, statement)
        sql(a, "INSERT INTO mall_order VALUES (1,100),(1,200),(2,100)")
        sql(a, """INSERT INTO mall_line VALUES
                  (1,100,11,500,1000,2,0),(1,100,12,500,800,1,0),
                  (1,200,21,500,500,5,0),(2,100,31,500,400,5,0)""")
        sql(a, """INSERT INTO mall_parcel (tenant_id,order_id,parcel_id,request_id) VALUES
                  (1,100,101,NULL),(1,100,102,NULL),(1,100,103,NULL),(1,100,104,NULL),
                  (1,200,201,NULL),(2,100,201,NULL)""")
        assert apply(a, 1, 100, 101, b"pack-a", [(11, 1)]) == "ALLOCATED"
        balances = """SELECT line_id,allocated,units-allocated FROM mall_line
                      WHERE tenant_id=1 AND order_id=100 ORDER BY line_id"""
        assert sql(observer, balances) == ((11,1,1),(12,0,1))
        print("first parcel: 1 allocated, 2 remain by original order lines")

        # A later invalid line must undo the earlier increment, detail, and saved request.
        p104 = """SELECT request_id FROM mall_parcel
                  WHERE tenant_id=1 AND order_id=100 AND parcel_id=104"""
        for foreign_line in (21, 31):
            reject(lambda: apply(a, 1, 100, 104, b"bad-scope", [(11, 1), (foreign_line, 1)]),
                   "line outside scope")
            assert sql(observer, balances) == ((11,1,1),(12,0,1))
            assert sql(observer, p104) == ((None,),)
            assert sql(observer, """SELECT COUNT(*) FROM parcel_line
                                    WHERE tenant_id=1 AND order_id=100 AND parcel_id=104""") == ((0,),)
        reject(lambda: apply(a, 1, 100, 201, b"wrong-parcel", [(11, 1)]), "parcel outside scope")
        try:
            sql(a, "INSERT INTO parcel_line VALUES (1,100,104,21,1)")
        except pymysql.err.IntegrityError as error:
            assert error.args[0] == 1452, error
        else:
            raise AssertionError("composite foreign key accepted a line from another order")
        print("wrong order/tenant: earlier valid increment, detail and request rolled back")

        started = Queue()
        aid = sql(a, "SELECT CONNECTION_ID()")[0][0]

        def race_loser():
            with closing(pymysql.connect(**cfg)) as b:
                reject(lambda: apply(b, 1, 100, 103, b"race-c", [(11, 1)], before_lock=started.put),
                       "insufficient remaining units")

        with ThreadPoolExecutor(max_workers=1) as pool:
            futures = []

            def hold_second_parcel():
                futures.append(pool.submit(race_loser))
                bid = started.get(timeout=3)
                deadline = time.monotonic() + 4
                while not sql(observer, """
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    WHERE l.OBJECT_SCHEMA='ship_lines' AND l.OBJECT_NAME='mall_line'
                      AND r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                """, (bid, aid)):
                    if futures[0].done() or time.monotonic() >= deadline:
                        raise AssertionError("expected real InnoDB order-line lock wait")
                    time.sleep(.025)
                assert sql(observer, balances) == ((11,1,1),(12,0,1))

            assert apply(a, 1, 100, 102, b"pack-b", [(12,1),(11,1)],
                         staged=hold_second_parcel) == "ALLOCATED"
            futures[0].result(timeout=5)
        assert sql(observer, balances) == ((11,2,0),(12,1,0))
        assert sql(observer, """SELECT request_id FROM mall_parcel
                                WHERE tenant_id=1 AND order_id=100 AND parcel_id=103""") == ((None,),)
        assert apply(a, 1, 100, 102, b"pack-b", [(11,1),(12,1)]) == "REPLAY"
        reject(lambda: apply(a, 1, 100, 102, b"pack-b", [(11,2),(12,1)]), "different request or lines")
        reject(lambda: apply(a, 1, 100, 104, b"pack-b", [(11,1)]), "another parcel")
        assert sql(observer, p104) == ((None,),)
        print("actual last-unit wait: one accepted, one rejected; replay consumes zero")

        result = sql(observer, (HERE / "parcel-values.sql").read_text(), (1, 100))
        assert result == ((101,1,1000),(102,2,1800)), result
        wrong = sql(observer, """SELECT SUM(a.qty*other.unit_cent),COUNT(*) FROM parcel_line a
              JOIN mall_line original USING(tenant_id,order_id,line_id)
              JOIN mall_line other ON other.tenant_id=a.tenant_id AND other.order_id=a.order_id
                                  AND other.sku_id=original.sku_id
              WHERE a.tenant_id=1 AND a.order_id=100""")
        assert wrong == ((5400,6),), wrong
        print("line-key allocation: 3 pieces, 2800 gross cents; SKU-only matched 6 rows, 5400 cents")
        check_lifecycle(cfg, a, observer, apply)
        check_handoff_http(cfg, a, observer)


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
