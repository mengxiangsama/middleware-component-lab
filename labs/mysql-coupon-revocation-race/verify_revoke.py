"""Policy fixture: only unheld issued coupons may be revoked."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
import signal
import sys
import time

import pymysql
from verify import interrupt, main


def checkout(db, tenant, coupon, buyer, order, hold=None):
    db.begin()
    try:
        with db.cursor() as c:
            c.execute("SELECT owner_id,state FROM coupon WHERE tenant=%s AND id=%s FOR UPDATE",
                      (tenant,coupon))
            if c.fetchone() != (buyer,"AVAILABLE"):
                db.rollback()
                return "UNAVAILABLE"
            c.execute("UPDATE coupon SET state='HELD',order_id=%s WHERE tenant=%s AND id=%s",
                      (order,tenant,coupon))
            c.execute("INSERT INTO checkout_order VALUES (%s,%s,%s)",(tenant,order,coupon))
            if hold:
                hold()
        db.commit()
        return "HELD"
    except BaseException:
        db.rollback()
        raise


def revoke(db, tenant, op, coupon, hold=None):
    # Called with approved tenant/operator scope; authorization itself is not implemented here.
    db.begin()
    try:
        with db.cursor() as c:
            c.execute("INSERT INTO revoke_receipt VALUES (%s,%s,%s,NULL) "
                      "ON DUPLICATE KEY UPDATE op_id=op_id",(tenant,op,coupon))
            c.execute("SELECT coupon_id,outcome FROM revoke_receipt "
                      "WHERE tenant=%s AND op_id=%s FOR UPDATE",(tenant,op))
            original, previous = c.fetchone()
            if original != coupon:
                db.rollback()
                return "CONFLICT"
            if previous:
                db.commit()
                return previous
            c.execute("SELECT state FROM coupon WHERE tenant=%s AND id=%s FOR UPDATE",
                      (tenant,coupon))
            row = c.fetchone()
            if not row:
                db.rollback()
                return "MISSING"
            state = row[0]
            outcome = {"AVAILABLE":"REVOKED","HELD":"HELD","REVOKED":"ALREADY_REVOKED"}[state]
            if outcome == "REVOKED":
                c.execute("UPDATE coupon SET state='REVOKED' WHERE tenant=%s AND id=%s",
                          (tenant,coupon))
            c.execute("UPDATE revoke_receipt SET outcome=%s WHERE tenant=%s AND op_id=%s",
                      (outcome,tenant,op))
            if hold:
                hold()
        db.commit()
        return outcome
    except BaseException:
        db.rollback()
        raise


def exercise(cfg,_data):
    with closing(pymysql.connect(**cfg)) as admin, admin.cursor() as cur:
        def q(sql,args=None):
            cur.execute(sql,args)
            return cur.fetchall()

        assert q("SELECT VERSION()") == (("8.0.46",),)
        q("CREATE DATABASE revoke_lab")
        q("USE revoke_lab")
        for stmt in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if stmt.strip():
                q(stmt)

        def pair(first,second,result_a,result_b):
            ids = {}
            locked, started, release = Event(), Event(), Event()

            def pause():
                locked.set()
                if not release.wait(10):
                    raise TimeoutError("restart test")

            def call(i,f):
                with closing(pymysql.connect(**cfg,database="revoke_lab")) as conn, conn.cursor() as c:
                    c.execute("SELECT CONNECTION_ID()")
                    ids[i]=c.fetchone()[0]
                    if i == 2:
                        started.set()
                    return f(conn,pause if i==1 else None)

            with ThreadPoolExecutor(2) as pool:
                a=pool.submit(call,1,first)
                try:
                    assert locked.wait(4)
                    b=pool.submit(call,2,second)
                    assert started.wait(4)
                    until=time.monotonic()+4
                    while time.monotonic()<until and not b.done():
                        if q("""SELECT 1 FROM performance_schema.data_lock_waits w
                          JOIN performance_schema.data_locks d ON d.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                          JOIN performance_schema.threads r ON w.REQUESTING_THREAD_ID=r.THREAD_ID
                          JOIN performance_schema.threads h ON w.BLOCKING_THREAD_ID=h.THREAD_ID
                          WHERE d.OBJECT_SCHEMA='revoke_lab' AND d.OBJECT_NAME='coupon'
                            AND r.PROCESSLIST_ID=%s AND h.PROCESSLIST_ID=%s""",(ids[2],ids[1])):
                            break
                        time.sleep(.03)
                    else:
                        raise AssertionError("must wait on the same issued coupon")
                finally:
                    release.set()
                assert a.result(10)==result_a and b.result(10)==result_b

        pair(lambda c,g: revoke(c,1,b"withdraw-first",100,g),
             lambda c,g: checkout(c,1,100,42,1000,g),"REVOKED","UNAVAILABLE")
        pair(lambda c,g: checkout(c,1,101,42,1001,g),
             lambda c,g: revoke(c,1,b"checkout-first",101,g),"HELD","HELD")
        assert q("SELECT id FROM checkout_order") == ((1001,),)
        assert q("SELECT id,state,order_id FROM coupon WHERE tenant=1 ORDER BY id") == (
            (100,"REVOKED",None),(101,"HELD",1001),(102,"AVAILABLE",None))
        assert revoke(admin,1,b"withdraw-first",100)=="REVOKED"
        assert revoke(admin,1,b"checkout-first",101)=="HELD"
        assert revoke(admin,1,b"withdraw-first",102)=="CONFLICT"

        def fail():
            raise ValueError("forced after writes")

        try:
            revoke(admin,1,b"retry",102,fail)
        except ValueError as err:
            assert str(err)=="forced after writes"
        else:
            raise AssertionError("expected rollback")
        assert q("SELECT state FROM coupon WHERE tenant=1 AND id=102") == (("AVAILABLE",),)
        assert q("SELECT outcome FROM revoke_receipt WHERE op_id='retry'") == ()
        assert revoke(admin,1,b"retry",102)=="REVOKED"
        assert q("SELECT state FROM coupon WHERE tenant=2 AND id=100") == (("AVAILABLE",),)
        print("Two actual lock waits: revocation first blocks checkout; checkout first preserves held coupon and order 1001")
        print("Same operation replays, changed coupon conflicts; forced failure rolls back coupon and receipt; tenant 2 unchanged")


if __name__=="__main__":
    signal.signal(signal.SIGTERM,interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]),exercise=exercise)
