"""One-payment commission projection, not a payment or withdrawal service."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql
from verify import execute as sql, interrupt, main, tx

P = b"paid-1"
Q = b"paid-2"
R = b"paid-settled"


def rounded(minor, bps):
    return minor*bps//10000


class ReplayRace(Exception):
    pass


def append_receipt(db, refund, payment, amount, before, after, disposition):
    try:
        sql(db, "INSERT INTO commission_refund_ledger VALUES (%s,%s,%s,%s,%s,%s)",
            (refund,payment,amount,before,after,disposition))
    except pymysql.err.IntegrityError as exc:
        # Both branches share the refund identity. Release locks and retry
        # the entire transaction on this specific primary-key collision.
        if exc.args[0]!=1062:
            raise
        raise ReplayRace from exc


def reverse_locked(db, payment, refund, amount, *, after_append=lambda: None, persist_review=False):
    """Call inside a transaction; input is already proven final/confirmed."""
    rows = sql(db, """SELECT paid_minor,rate_bps,refunded_minor,net_minor,lifecycle
                      FROM pending_commission WHERE payment_id=%s FOR UPDATE""", (payment,))
    if not rows:
        return ("PAYMENT_MISSING",)
    prior = sql(db, """SELECT payment_id,refund_minor,prior_net_minor,new_net_minor,disposition
                       FROM commission_refund_ledger WHERE refund_id=%s""", (refund,))
    if prior:
        original_payment, original_amount, before, after, disposition = prior[0]
        if (original_payment, original_amount) != (payment, amount):
            return ("CONFLICT",)
        if disposition == "SETTLED_REVIEW":
            return ("SETTLED_RECONCILE",)
        return ("REPLAY",before,after)
    paid, rate, refunded, available, lifecycle = rows[0]
    if lifecycle!="PENDING":
        if persist_review:
            append_receipt(db, refund, payment, amount, available, available, "SETTLED_REVIEW")
            after_append()
        return ("SETTLED_RECONCILE",)
    if amount>paid-refunded:
        return ("OVERPAID",)
    cumulative = refunded+amount
    target = rounded(paid-cumulative,rate)
    assert available==rounded(paid-refunded,rate)
    append_receipt(db, refund, payment, amount, available, target, "APPLIED")
    after_append()
    sql(db, "UPDATE pending_commission SET refunded_minor=%s,net_minor=%s WHERE payment_id=%s",
        (cumulative,target,payment))
    return ("APPLIED",available,target)


def reverse(db, payment, refund, amount, status, *, after_append=lambda: None):
    if status!="CONFIRMED":
        return ("NOT_CONFIRMED",)
    if type(amount) is not int or not 0<amount<=2**63-1:
        raise ValueError("refund amount must be positive integer cents")
    for attempt in range(2):
        try:
            with tx(db):
                return reverse_locked(db,payment,refund,amount,after_append=after_append)
        except ReplayRace:
            if attempt:
                raise


def state(db,payment=P):
    return sql(db, """SELECT promoter,refunded_minor,net_minor FROM pending_commission
                      WHERE payment_id=%s""", (payment,))[0]


def audit(db):
    return sql(db, """SELECT refund_id,payment_id,refund_minor,prior_net_minor,new_net_minor
                      FROM commission_refund_ledger ORDER BY refund_id""")


def wait_on_primary(observer, waiter, owner, table, pending):
    deadline=time.monotonic()+4
    while time.monotonic()<deadline:
        if pending.done():
            raise AssertionError(f"early contender outcome {pending.result()!r}")
        observed=sql(observer,"""
            SELECT 1 FROM performance_schema.data_lock_waits w
            JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
            JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
            JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
            WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
              AND l.OBJECT_NAME=%s AND l.INDEX_NAME='PRIMARY'
        """,(waiter,owner,table))
        if observed:
            assert not pending.done()
            return
        time.sleep(.04)
    raise AssertionError(f"no observed PK wait on {table}")


def exercise(config, _data):
    with closing(pymysql.connect(**config)) as admin:
        assert sql(admin,"SELECT VERSION()")==(("8.0.46",),)
        sql(admin,"CREATE DATABASE lab")
    cfg=dict(config,database="lab")
    with closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as read:
        for statement in Path(__file__).with_name("refund-adjustment.sql").read_text().strip().rstrip(";").split(";"):
            sql(writer,statement)
        sql(writer, """INSERT INTO pending_commission
                        (payment_id,promoter,paid_minor,rate_bps,net_minor,lifecycle)
                        VALUES (%s,'original-A',19999,100,199,'PENDING'),
                               (%s,'another-B',19999,200,399,'PENDING'),
                               (%s,'original-A',19999,100,199,'SETTLED')""",(P,Q,R))
        baseline=(b"original-A",0,199)
        assert reverse(writer,P,b"one",50,"UNKNOWN")==("NOT_CONFIRMED",)
        assert reverse(writer,R,b"settled",50,"CONFIRMED")==("SETTLED_RECONCILE",)
        assert reverse(writer,b"absent",b"missing",50,"CONFIRMED")==("PAYMENT_MISSING",)
        assert state(read)==baseline and audit(read)==()

        def fault():
            assert state(read)==baseline and audit(read)==()
            raise RuntimeError("after ledger insert, before projection update")

        try:
            reverse(writer,P,b"one",50,"CONFIRMED",after_append=fault)
        except RuntimeError as exc:
            assert str(exc)=="after ledger insert, before projection update"
        else:
            raise AssertionError("fault did not fire")
        assert state(read)==baseline and audit(read)==()

        ids=Queue()
        writer_id=sql(writer,"SELECT CONNECTION_ID()")[0][0]

        def contender(payment, refund, amount):
            with closing(pymysql.connect(**cfg)) as another:
                sql(another,"SET SESSION innodb_lock_wait_timeout=8")
                ids.put(sql(another,"SELECT CONNECTION_ID()")[0][0])
                return reverse(another,payment,refund,amount,"CONFIRMED")

        with ThreadPoolExecutor(max_workers=1) as thread:
            with tx(writer):
                assert reverse_locked(writer,P,b"one",50)==("APPLIED",199,199)
                pending=thread.submit(contender,P,b"two",50)
                wait_on_primary(read,ids.get(timeout=3),writer_id,"pending_commission",pending)
                assert state(read)==baseline and audit(read)==()
            assert pending.result(timeout=5)==("APPLIED",199,198)
        assert state(read)==(b"original-A",100,198)
        assert reverse(writer,P,b"one",50,"CONFIRMED")==("REPLAY",199,199)
        assert reverse(writer,P,b"one",51,"CONFIRMED")==("CONFLICT",)
        assert reverse(writer,Q,b"one",50,"CONFIRMED")==("CONFLICT",)

        # The remainder reverses exactly what's still pending, not more.
        assert reverse(writer,P,b"tail",19899,"CONFIRMED")==("APPLIED",198,0)
        assert reverse(writer,P,b"tail",19899,"CONFIRMED")==("REPLAY",198,0)
        assert reverse(writer,P,b"beyond",1,"CONFIRMED")==("OVERPAID",)
        rows=audit(read)
        assert rows==((b"one",P,50,199,199),(b"tail",P,19899,198,0),(b"two",P,50,199,198))
        assert sum(row[2] for row in rows)==19999
        assert sum(row[3]-row[4] for row in rows)==199
        assert state(read)==(b"original-A",19999,0)
        assert state(read,Q)==(b"another-B",0,399) and state(read,R)==(b"original-A",0,199)
        # Conflicting global refund identity races across different payment locks.
        x=b"paid-race-x"
        y=b"paid-race-y"
        for payment in (x,y):
            sql(writer, """INSERT INTO pending_commission VALUES
                           (%s,'same-original',10000,200,0,200,'PENDING')""",(payment,))
        with ThreadPoolExecutor(max_workers=1) as thread:
            with tx(writer):
                assert reverse_locked(writer,x,b"race",1)==("APPLIED",200,199)
                pending=thread.submit(contender,y,b"race",1)
                ids.get(timeout=3)
                deadline=time.monotonic()+4
                while time.monotonic()<deadline:
                    if pending.done():
                        raise AssertionError(f"early cross-payment outcome: {pending.result()!r}")
                    locks=sql(read,"""SELECT LOCK_STATUS FROM performance_schema.data_locks
                                      WHERE OBJECT_SCHEMA='lab' AND OBJECT_NAME='commission_refund_ledger'
                                        AND INDEX_NAME='PRIMARY' AND LOCK_DATA=%s""",("0x"+b"race".hex().upper(),))
                    if {row[0] for row in locks}=={"GRANTED","WAITING"}:
                        break
                    time.sleep(.04)
                else:
                    raise AssertionError("duplicate refund did not wait on exact refund PK")
            assert pending.result(timeout=5)==("CONFLICT",)
        assert state(read,x)==(b"same-original",1,199)
        assert state(read,y)==(b"same-original",0,200)
        assert sql(read,"SELECT payment_id FROM commission_refund_ledger WHERE refund_id=%s",(b"race",))==((x,),)
        print("cross-payment refund-id race waited on unique key and did not adjust the losing payment")
        print("2 × 50 refund cents: independent rounding reverses 0; cumulative net 199 -> 199 -> 198")
        print("observed same-payment PRIMARY lock wait; confirmed-only; fault after append rolled back without changing projection")
        print("replay preserves original result; identity/amount conflict refused; full refund ends at 0; settled untouched")


if __name__=="__main__":
    signal.signal(signal.SIGTERM,interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]),exercise=exercise)
