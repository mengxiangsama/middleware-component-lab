"""Apply synthetic, already-authenticated capture evidence to an isolated MySQL."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from dataclasses import dataclass, replace
from pathlib import Path
from queue import Queue
import runpy
import signal
import sys
import time

import pymysql


HERE = Path(__file__).resolve().parent
fixture = runpy.run_path(str(HERE.parent / "mysql-commission-settlement" / "verify.py"))
sql, tx = fixture["execute"], fixture["tx"]


@dataclass(frozen=True)
class Capture:
    channel: bytes
    merchant: bytes
    notification: bytes
    order_id: int
    trade: bytes
    currency: bytes
    amount: int


class Reject(Exception):
    """Known business rejection; must roll back any tentative inbox insert."""


class AbortForTest(Exception):
    pass


def insert_or_duplicate(conn, statement, params):
    try:
        sql(conn, statement, params)
        return True
    except pymysql.err.IntegrityError as exc:
        if exc.args[0] != 1062:
            raise
        return False


def post_capture(conn, notice, *, abort_for_test=False):
    """Inside READ COMMITTED and short transaction; never handle raw callback here."""
    n = notice
    for value, max_len in ((n.channel, 16), (n.merchant, 32), (n.notification, 64), (n.trade, 64)):
        if not isinstance(value, bytes) or not 0 < len(value) <= max_len:
            raise Reject("INVALID_INPUT")
    if (not isinstance(n.currency, bytes) or len(n.currency) != 3 or not n.currency.isalpha()
            or not n.currency.isupper() or type(n.amount) is not int
            or not 0 < n.amount <= 2**64-1 or type(n.order_id) is not int or not 0 < n.order_id <= 2**64-1):
        raise Reject("INVALID_INPUT")

    rows = sql(conn, """
        SELECT channel,merchant,currency,expected_minor,state FROM sale_order WHERE id=%s FOR UPDATE
    """, (n.order_id,))
    if not rows or rows[0][:2] != (n.channel, n.merchant):
        raise Reject("UNMATCHED_ORDER")
    _, _, currency, expected, state = rows[0]
    scope = (n.channel, n.merchant)
    fields = (n.order_id, n.currency, n.amount)
    # Inbox rows are immutable. After duplicate-key result a fresh RC read checks the winner.
    if not insert_or_duplicate(conn, """
        INSERT INTO pay_inbox(channel,merchant,notification,order_id,currency,amount_minor,trade)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
    """, (*scope, n.notification, *fields, n.trade)):
        prior = sql(conn, """SELECT order_id,currency,amount_minor,trade FROM pay_inbox
                             WHERE channel=%s AND merchant=%s AND notification=%s""",
                    (*scope, n.notification))
        if prior != ((*fields, n.trade),):
            raise Reject("NOTIFICATION_CONFLICT")
        return "SAME_NOTIFICATION"

    if (currency, expected) != (n.currency, n.amount):
        raise Reject("AMOUNT_OR_CURRENCY_MISMATCH")

    disposition = "FIRST_PAYMENT" if state == "PENDING" else "PENDING_REVIEW"
    if not insert_or_duplicate(conn, """
        INSERT INTO pay_trade VALUES (%s,%s,%s,%s,%s,%s,%s)
    """, (*scope, n.trade, *fields, disposition)):
        prior = sql(conn, """SELECT order_id,currency,amount_minor FROM pay_trade
                             WHERE channel=%s AND merchant=%s AND trade=%s""", (*scope, n.trade))
        if prior != (fields,):
            raise Reject("TRADE_BINDING_CONFLICT")
        return "SAME_TRADE"

    if disposition == "FIRST_PAYMENT":
        with conn.cursor() as cursor:
            changed = cursor.execute("UPDATE sale_order SET state='PAID' WHERE id=%s AND state='PENDING'",
                                     (n.order_id,))
            if changed != 1:
                raise RuntimeError("expected one order state transition")
        sql(conn, "INSERT INTO fulfillment_outbox VALUES (%s,%s,%s,%s)",
            (n.order_id, *scope, n.trade))
    if abort_for_test:
        raise AbortForTest
    return disposition


def process(conn, notice, **kwargs):
    try:
        with tx(conn):
            return post_capture(conn, notice, **kwargs)
    except Reject as rejection:
        return str(rejection)


def connect(cfg):
    conn = pymysql.connect(**cfg)
    try:
        sql(conn, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        sql(conn, "SET SESSION innodb_lock_wait_timeout=8")
    except BaseException:
        conn.close()
        raise
    return conn


def exercise(config, _data):
    with ExitStack() as stack:
        admin = stack.enter_context(closing(pymysql.connect(**config)))
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        sql(admin, "CREATE DATABASE lab")
        cfg = dict(config, database="lab")
        write, observer = (stack.enter_context(closing(connect(cfg))) for _ in range(2))
        for statement in (HERE / "schema.sql").read_text().strip().rstrip(";").split(";"):
            sql(write, statement)
        sql(write, """
            INSERT INTO sale_order(id,channel,merchant,currency,expected_minor) VALUES
              (101,'sandbox','M1','CNY',1990),(102,'sandbox','M1','CNY',1990),
              (103,'sandbox','M2','CNY',1990)
        """)
        first = Capture(b"sandbox", b"M1", b"N-1", 101, b"T-1", b"CNY", 1990)
        other = replace(first, notification=b"N-2", trade=b"T-2")

        def counts():
            return tuple(sql(observer, f"SELECT COUNT(*) FROM {table}")[0][0]
                         for table in ("pay_inbox", "pay_trade", "fulfillment_outbox"))

        try:
            process(write, first, abort_for_test=True)
        except AbortForTest:
            pass
        else:
            raise AssertionError("missing rollback injection")
        assert counts() == (0, 0, 0)
        assert sql(observer, "SELECT state FROM sale_order WHERE id=101") == (("PENDING",),)

        entered = Queue()

        def concurrent(other_notice):
            with closing(connect(cfg)) as second:
                entered.put(sql(second, "SELECT CONNECTION_ID()")[0][0])
                return process(second, other_notice)

        writer_id = sql(write, "SELECT CONNECTION_ID()")[0][0]
        with ThreadPoolExecutor(max_workers=1) as threads:
            with tx(write):
                assert post_capture(write, first) == "FIRST_PAYMENT"
                future = threads.submit(concurrent, other)
                other_id = entered.get(timeout=3)
                deadline = time.monotonic() + 4
                while not sql(observer, """
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                """, (other_id, writer_id)):
                    if future.done() or time.monotonic() > deadline:
                        raise AssertionError("no observed competing capture wait")
                    time.sleep(0.03)
                assert counts() == (0, 0, 0)
            assert future.result(timeout=5) == "PENDING_REVIEW"
        assert counts() == (2, 2, 1)
        print("order 101 rollback left PENDING; observed InnoDB contention; T-1 paid, T-2 review, one outbox")

        assert process(write, first) == "SAME_NOTIFICATION"
        assert process(write, replace(first, notification=b"N-3")) == "SAME_TRADE"
        assert process(write, replace(other, notification=b"N-4")) == "SAME_TRADE"
        assert process(write, replace(first, amount=1991)) == "NOTIFICATION_CONFLICT"
        assert process(write, replace(first, order_id=102)) == "NOTIFICATION_CONFLICT"
        assert process(write, replace(first, notification=b"N-mismatch", amount=1991)) == "AMOUNT_OR_CURRENCY_MISMATCH"
        assert process(write, replace(first, notification=b"N-currency", currency=b"USD")) == "AMOUNT_OR_CURRENCY_MISMATCH"
        assert process(write, replace(first, notification=b"N-bind", order_id=102)) == "TRADE_BINDING_CONFLICT"
        assert counts() == (4, 2, 1)
        assert sql(observer, """SELECT trade,outcome,amount_minor FROM pay_trade WHERE order_id=101 ORDER BY trade""") == (
            (b"T-1", "FIRST_PAYMENT", 1990), (b"T-2", "PENDING_REVIEW", 1990),
        )
        assert sql(observer, "SELECT order_id,trade FROM fulfillment_outbox") == ((101, b"T-1"),)
        assert sql(observer, "SELECT state FROM sale_order WHERE id=101") == (("PAID",),)
        assert sql(observer, "SELECT state FROM sale_order WHERE id=102") == (("PENDING",),)
        print("new notification IDs for both existing trades do not add effects; changed cents/currency/rebinding rejected")

        assert process(write, replace(first, merchant=b"M2", order_id=103)) == "FIRST_PAYMENT"
        assert counts() == (5, 3, 2)
        assert sql(observer, "SELECT order_id,merchant,trade FROM fulfillment_outbox ORDER BY order_id") == (
            (101, b"M1", b"T-1"), (103, b"M2", b"T-1"),
        )
        print("isolated second synthetic merchant: same textual notification/trade keys are separately scoped")
        print("MySQL 8.0.46 InnoDB READ COMMITTED; no provider or fulfillment transport")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    fixture["main"](*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
