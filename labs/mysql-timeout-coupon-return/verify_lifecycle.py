from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from lifecycle import CannotReserve, InconsistentReservation, change, close_expired, reserve
from verify import execute, interrupt, main, tx


class AbortFixture(Exception):
    pass


def state(conn, coupon, *orders):
    member_coupon = execute(conn, """
        SELECT state,held_order,generation,expires_at
        FROM user_coupon WHERE id=%s
    """, (coupon,))[0]
    order_state = tuple(execute(conn, "SELECT status,coupon_generation FROM mall_order WHERE id=%s",
                                (order,))[0] for order in orders)
    available = execute(conn, "SELECT available FROM sku_stock WHERE id=1")[0][0]
    return member_coupon, order_state, available


def wait_for_coupon(conn, waiter, holder, pending):
    deadline = time.monotonic() + 5
    while not execute(conn, """
        SELECT 1 FROM performance_schema.data_lock_waits w
        JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
        JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
        JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
             AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
        WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
          AND l.OBJECT_SCHEMA='coupon_lifecycle_lab' AND l.OBJECT_NAME='user_coupon'
          AND l.INDEX_NAME='PRIMARY' AND l.LOCK_TYPE='RECORD'
    """, (waiter, holder)):
        assert not pending.done() and time.monotonic() < deadline, "did not observe coupon PK wait"
        time.sleep(0.02)


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as observer:
        assert execute(observer, "SELECT VERSION(),@@bind_address,@@transaction_isolation") == (
            ("8.0.46", "127.0.0.1", "REPEATABLE-READ"),
        )
        assert execute(observer, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        execute(observer, "CREATE DATABASE coupon_lifecycle_lab")
        execute(observer, "USE coupon_lifecycle_lab")
        schema = Path(__file__).with_name("schema.sql").read_text()
        for sql in filter(str.strip, schema.split(";")):
            execute(observer, sql)
        execute(observer, """
            INSERT INTO user_coupon (id,member_id,template_id,expires_at)
            VALUES (501,9,7,200),(502,9,7,200),(503,9,7,140),(504,9,7,200),
                   (505,9,7,200),(506,9,7,200)
        """)
        execute(observer, "INSERT INTO sku_stock VALUES (1,10)")
        execute(observer, """
            INSERT INTO mall_order VALUES
            (101,9,501,NULL,1,1,150,'DRAFT'), (102,9,501,NULL,1,3,240,'DRAFT'),
            (103,9,501,NULL,1,1,250,'DRAFT'), (104,10,502,NULL,1,1,250,'DRAFT'),
            (105,9,502,NULL,1,2,160,'DRAFT'), (106,9,503,NULL,1,1,145,'DRAFT'),
            (107,9,504,NULL,1,1,150,'DRAFT'), (108,9,505,NULL,1,1,150,'DRAFT'),
            (109,9,506,NULL,1,50,180,'DRAFT'), (110,9,502,NULL,1,1,250,'DRAFT')
        """)
        config = dict(cfg, database="coupon_lifecycle_lab")
        waiting = Queue()

        def next_order():
            with closing(pymysql.connect(**config)) as second:
                execute(second, "SET SESSION innodb_lock_wait_timeout=8")
                waiting.put(execute(second, "SELECT CONNECTION_ID()")[0][0])
                return reserve(second, 102, lambda: 150)

        with closing(pymysql.connect(**config)) as writer, ThreadPoolExecutor(max_workers=1) as pool:
            assert reserve(writer, 101, lambda: 100) == "RESERVED"
            assert close_expired(writer, 101, lambda: 149) == "NOT_ELIGIBLE"
            original = (("HELD", 101, 1, 200), (("PENDING", 1), ("DRAFT", None)), 9)
            assert state(observer, 501, 101, 102) == original
            holder = execute(writer, "SELECT CONNECTION_ID()")[0][0]
            jobs = []

            def while_closing():
                work = pool.submit(next_order)
                jobs.append(work)
                wait_for_coupon(observer, waiting.get(timeout=4), holder, work)
                assert state(observer, 501, 101, 102) == original

            assert close_expired(writer, 101, lambda: 150, before_commit=while_closing) == "CLOSED"
            assert jobs[0].result(timeout=5) == "RESERVED"
            reused = (("HELD", 102, 2, 200), (("CLOSED", 1), ("PENDING", 2)), 7)
            assert state(observer, 501, 101, 102) == reused

            # Negative control in a rollback-only transaction. Coupon status + ID
            # alone would free order B's current reservation when A is replayed.
            try:
                with tx(writer):
                    assert change(writer, """
                        UPDATE user_coupon SET state='FREE',held_order=NULL
                        WHERE id=%s AND state='HELD'
                    """, (501,)) == 1
                    assert state(writer, 501, 101, 102)[0] == ("FREE", None, 2, 200)
                    raise AbortFixture
            except AbortFixture:
                pass
            assert close_expired(writer, 101, lambda: 151) == "ALREADY_CLOSED"
            assert state(observer, 501, 101, 102) == reused
            assert state(observer, 502)[0] == ("FREE", None, 0, 200)
            print("A: closed at 150; B waited on coupon PRIMARY, now owns generation 2; stock=7")
            print("unsafe status-only return would free B (rolled back); replay A leaves B intact")

            assert reserve(writer, 104, lambda: 100) == "COUPON_OR_DEADLINE_INELIGIBLE"
            assert reserve(writer, 105, lambda: 100) == "RESERVED"
            held = (("HELD", 105, 1, 200), (("PENDING", 1),), 5)
            after = (("FREE", None, 1, 200), (("CLOSED", 1),), 7)

            def fail_after_writes():
                assert state(writer, 502, 105) == after
                assert state(observer, 502, 105) == held
                raise AbortFixture

            try:
                close_expired(writer, 105, lambda: 160, before_commit=fail_after_writes)
            except AbortFixture:
                pass
            else:
                raise AssertionError("expected injected rollback")
            assert state(observer, 502, 105) == held
            assert close_expired(writer, 105, lambda: 160) == "CLOSED"
            assert state(observer, 502, 105) == after
            print("injected failure after all writes: PENDING/HELD/5; retry: CLOSED/FREE/7")

            assert reserve(writer, 106, lambda: 100) == "RESERVED"
            assert close_expired(writer, 106, lambda: 145) == "CLOSED"
            assert state(observer, 503, 106)[0] == ("FREE", None, 1, 140)
            assert close_expired(writer, 102, lambda: 240) == "CLOSED"
            assert reserve(writer, 103, lambda: 240) == "COUPON_OR_DEADLINE_INELIGIBLE"
            # Coupon 502 has expiry 200 and is free; exact boundary, not just past.
            assert reserve(writer, 110, lambda: 200) == "COUPON_OR_DEADLINE_INELIGIBLE"
            assert state(observer, 502, 110)[0] == ("FREE", None, 1, 200)
            print("return preserves expiry; FREE coupon rejected at t=200 and after expiry")

            assert reserve(writer, 107, lambda: 100) == "RESERVED"
            assert reserve(writer, 108, lambda: 100) == "RESERVED"
            # Fixture setup for already-reconciled paid and payment-unknown
            # states. This is not a payment/notifier implementation.
            with tx(writer):
                change(writer, "UPDATE mall_order SET status='PAID' WHERE id=107", ())
                change(writer, "UPDATE user_coupon SET state='USED' WHERE id=504", ())
                change(writer, "UPDATE mall_order SET status='PAYMENT_UNKNOWN' WHERE id=108", ())
            paid, unknown = state(observer, 504, 107), state(observer, 505, 108)
            assert close_expired(writer, 107, lambda: 200) == "NOT_ELIGIBLE"
            assert close_expired(writer, 108, lambda: 200) == "PAYMENT_REVIEW"
            assert state(observer, 504, 107) == paid
            assert state(observer, 505, 108) == unknown

            # A deliberately inconsistent fixture: same order and instance,
            # different generation. No partial return is allowed.
            with tx(writer):
                change(writer, "UPDATE mall_order SET status='PENDING' WHERE id=108", ())
                change(writer, "UPDATE user_coupon SET generation=generation+1 WHERE id=505", ())
            corrupt = state(observer, 505, 108)
            try:
                close_expired(writer, 108, lambda: 200)
            except InconsistentReservation:
                pass
            else:
                raise AssertionError("generation mismatch must not restore stock")
            assert state(observer, 505, 108) == corrupt
            before = state(observer, 506, 109)
            try:
                reserve(writer, 109, lambda: 100)
            except CannotReserve:
                pass
            else:
                raise AssertionError("stock must reject reservation")
            assert state(observer, 506, 109) == before
            print("paid/unknown/mismatched generation unchanged; checkout out-of-stock rolls back hold")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
