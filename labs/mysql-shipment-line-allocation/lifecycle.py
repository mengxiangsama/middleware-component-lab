"""Release local order-line allocations only before the durable handoff gate."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import re
import time

import pymysql

from verify import execute as sql, tx


def transition(conn, scope, action, *, carrier_ref=None, before_lock=None, after_release=None, staged=None):
    if action not in ("cancel", "begin_handoff"):
        raise ValueError("unsupported parcel action")
    if action == "begin_handoff" and (not isinstance(carrier_ref, str)
                                      or not re.fullmatch(r"[a-z0-9-]{1,64}", carrier_ref)):
        raise ValueError("a stable server-generated carrier reference is required")
    with tx(conn):
        if before_lock:
            before_lock(sql(conn, "SELECT CONNECTION_ID()")[0][0])
        rows = sql(conn, """SELECT request_id,phase FROM mall_parcel
                            WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s FOR UPDATE""", scope)
        if not rows or rows[0][0] is None:
            return "NOT_ALLOCATED"
        _, phase = rows[0]
        if phase != "PRE_HANDOFF":
            return phase
        if action == "cancel":
            entries = sql(conn, """SELECT line_id,qty FROM parcel_line
                                  WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s
                                  ORDER BY line_id FOR UPDATE""", scope)
            if not entries:
                raise RuntimeError("allocated parcel has no lines")
            for line, qty in entries:
                with conn.cursor() as cur:
                    written = cur.execute("""UPDATE mall_line SET allocated=allocated-%s
                    WHERE tenant_id=%s AND order_id=%s AND line_id=%s AND allocated>=%s""",
                                          (qty, *scope[:2], line, qty))
                if written != 1:
                    raise RuntimeError("allocation ledger mismatch")
                if after_release:
                    after_release(line)
            phase = "CANCELLED"
        else:
            # Committed dispatch fence, not proof the carrier has seen a request.
            details = sql(conn, """SELECT qty FROM parcel_line
                                   WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s FOR UPDATE""", scope)
            qty = sum(row[0] for row in details)
            if qty < 1:
                raise RuntimeError("allocated parcel has no lines")
            sql(conn, "INSERT INTO handoff_intent VALUES (%s,%s,%s,%s,%s,NULL)", (*scope, carrier_ref, qty))
            phase = "HANDOFF_PENDING"
        sql(conn, """UPDATE mall_parcel SET phase=%s
                    WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s""", (phase, *scope))
        if staged:
            staged()
    return "HANDOFF_STARTED" if action == "begin_handoff" else phase


def check_lifecycle(cfg, a, observer, apply):
    balances = """SELECT line_id,allocated,units-allocated FROM mall_line
                  WHERE tenant_id=1 AND order_id=100 ORDER BY line_id"""
    bound = (1, 100, 102)
    before = ((11,2,0), (12,1,0))
    aid = sql(a, "SELECT CONNECTION_ID()")[0][0]
    assert sql(observer, balances) == before

    def fail_on_first(line):
        assert line == 11
        raise RuntimeError("fixture interruption after first released line")

    try:
        transition(a, bound, "cancel", after_release=fail_on_first)
    except RuntimeError as err:
        assert str(err) == "fixture interruption after first released line", err
    else:
        raise AssertionError("missing expected rollback")
    assert sql(observer, balances) == before
    assert sql(observer, "SELECT phase FROM mall_parcel WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s",
               bound) == (("PRE_HANDOFF",),)

    def race(scope, first, second, first_expected, second_expected):
        ready = Queue()
        future = None

        def contender():
            with closing(pymysql.connect(**cfg)) as b:
                return transition(b, scope, second, carrier_ref=f'old-{scope[2]}', before_lock=ready.put)

        with ThreadPoolExecutor(max_workers=1) as pool:
            def hold():
                nonlocal future
                future = pool.submit(contender)
                bid = ready.get(timeout=3)
                deadline = time.monotonic() + 4
                while not sql(observer, """SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    WHERE l.OBJECT_SCHEMA='ship_lines' AND l.OBJECT_NAME='mall_parcel'
                      AND r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s""", (bid, aid)):
                    if future.done() or time.monotonic() >= deadline:
                        raise AssertionError("no real wait on parcel status row")
                    time.sleep(.025)

            assert transition(a, scope, first, carrier_ref=f'old-{scope[2]}', staged=hold) == first_expected
            assert future.result(timeout=5) == second_expected

    race(bound, "cancel", "begin_handoff", "CANCELLED", "CANCELLED")
    assert sql(observer, balances) == ((11,1,1), (12,0,1))
    assert transition(a, bound, "cancel") == "CANCELLED"
    assert apply(a, *bound, b"pack-b", [(11,1),(12,1)]) == "CANCELLED"
    assert sql(observer, balances) == ((11,1,1), (12,0,1))
    assert sql(observer, """SELECT line_id,qty FROM parcel_line WHERE tenant_id=%s AND order_id=%s
                           AND parcel_id=%s ORDER BY line_id""", bound) == ((11,1),(12,1))
    values = (Path(__file__).with_name("parcel-values.sql")).read_text()
    assert sql(observer, values, (1, 100)) == ((101,1,1000),)

    race((1,100,101), "begin_handoff", "cancel", "HANDOFF_STARTED", "HANDOFF_PENDING")
    assert transition(a, (1,100,101), "begin_handoff", carrier_ref="old-101-replay") == "HANDOFF_PENDING"
    assert transition(a, (1,100,101), "cancel") == "HANDOFF_PENDING"
    assert transition(a, (2,100,101), "cancel") == "NOT_ALLOCATED"
    assert transition(a, (1,100,104), "begin_handoff", carrier_ref="no-lines") == "NOT_ALLOCATED"
    assert sql(observer, balances) == ((11,1,1), (12,0,1))

    assert apply(a, 1, 100, 103, b"new-pack", [(11,1),(12,1)]) == "ALLOCATED"
    assert transition(a, bound, "cancel") == "CANCELLED"
    assert sql(observer, balances) == before
    assert sql(observer, values, (1,100)) == ((101,1,1000),(103,2,1800))
    print("cancel before handoff releases lines 11/12 once; rollback preserves both and status")
    print("real parcel-row waits: cancel blocks dispatch; handoff-pending blocks release")
    print("cancelled parcel lines kept for audit; reallocates by new parcel, active total returns to 2800")
