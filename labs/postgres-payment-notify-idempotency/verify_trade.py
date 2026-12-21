"""Real contention on separate order, trade and event keys, using synthetic receipts."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from queue import Queue
import time

import psycopg

from capture import Conflict, Payment, _apply, record


def event(order, notice, trade, merchant="shop", provider="mock-pay"):
    return Payment(provider, merchant, notice, trade, order, 1990, "CNY")


def boundary(db, apply_callback):
    # The original API has no trade field. Show what is lost by discarding it.
    payments = [event("X", "nx", "T1"), event("Y", "ny", "T1")]
    for p in payments:
        with db.transaction():
            db.execute("INSERT INTO orders VALUES (%s,1990,'CNY','PENDING')", (p.order_id,))
            assert apply_callback(db, p.order_id, p.event_id, p.cents, p.currency) == "accepted"
    assert db.execute("""
        SELECT id, status FROM orders JOIN fulfillment_outbox ON id = order_id
        WHERE id IN ('X','Y') ORDER BY id
    """).fetchall() == [("X", "PAID"), ("Y", "PAID")]
    print("CONTROL event-only: T1 omitted, X and Y both PAID, outbox=2")


def submit(db, payment):
    # Conflicts must cross the transaction boundary before being handled.
    try:
        return record(db, payment)
    except Conflict as exc:
        return str(exc)


def totals(db):
    return db.execute("""
        SELECT (SELECT count(*) FROM pay_trade), (SELECT count(*) FROM pay_notice),
               (SELECT count(*) FROM pay_outbox),
               (SELECT count(*) FROM sale_order WHERE status = 'PAID')
    """).fetchone()


def expect_timeout(config, waiting):
    # The tentative trade is invisible, but its unique key is already held.
    with psycopg.connect(**config, autocommit=True) as db:
        db.execute("SET lock_timeout='120ms'")
        db.execute("SET statement_timeout='3s'")
        try:
            record(db, waiting)
        except psycopg.errors.LockNotAvailable as exc:
            assert exc.sqlstate == "55P03"
        else:
            raise AssertionError("expected a bounded wait on the tentative trade")
        assert not db.execute("SELECT 1 FROM pay_trade WHERE trade_id=%s",
                              (waiting.trade_id,)).fetchall()
        print(f"PASS {waiting.order_id}/{waiting.trade_id}: lock timeout 55P03, no committed trade")


def race(config, observer, first, second, blocked_on, expected, *, rollback=False, waiting=None):
    ready = Queue()

    def compete():
        with psycopg.connect(**config, autocommit=True) as db:
            db.execute("SET statement_timeout='8s'")
            ready.put(db.info.backend_pid)
            return submit(db, second)

    before = totals(observer)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with psycopg.connect(**config, autocommit=True) as leader:
            with leader.transaction(force_rollback=rollback):
                assert _apply(leader, first) == "ACCEPTED"
                job = pool.submit(compete)
                pid = ready.get(timeout=4)
                deadline = time.monotonic() + 4
                while True:
                    row = observer.execute("""
                        SELECT pg_blocking_pids(pid), query FROM pg_stat_activity WHERE pid=%s
                    """, (pid,)).fetchone()
                    if row and leader.info.backend_pid in row[0]:
                        assert blocked_on in row[1], row[1]
                        break
                    if job.done() or time.monotonic() > deadline:
                        raise AssertionError("no observed wait on " + blocked_on)
                    time.sleep(0.02)
                if waiting is not None:
                    expect_timeout(config, waiting)
                assert totals(observer) == before
            assert job.result(timeout=6) == expected
    end = "rollback" if rollback else "commit"
    print(f"PASS {first.order_id}/{second.order_id}: blocked on {blocked_on}, {end} -> {expected}")


def verify(config, apply_callback):
    with psycopg.connect(**config, autocommit=True) as db:
        boundary(db, apply_callback)
        db.execute(Path(__file__).with_name("trade.sql").read_text(encoding="utf-8"))
        for oid in "ABCDEFGHMP":
            db.execute("INSERT INTO sale_order VALUES (%s,%s,%s,1990,'CNY',%s)",
                       (oid, "other-pay" if oid == "P" else "mock-pay",
                        "other-shop" if oid == "M" else "shop", "CLOSED" if oid == "C" else "PENDING"))

        a = event("A", "n1", "T1")
        b = event("B", "n2", "T1")
        race(config, db, a, b, "INSERT INTO pay_trade", "trade-conflict")
        assert totals(db) == (1, 1, 1, 1)
        assert db.execute("SELECT order_id FROM pay_outbox").fetchall() == [("A",)]
        assert db.execute("SELECT status FROM sale_order WHERE id='B'").fetchone() == ("PENDING",)
        assert not db.execute("SELECT 1 FROM pay_notice WHERE event_id='n2'").fetchall()

        # No response from the first connection is needed for recovery.
        assert record(db, a) == "same-event:ACCEPTED"
        assert record(db, replace(a, event_id="n3")) == "same-trade:ACCEPTED"
        assert submit(db, replace(a, trade_id="orphan")) == "event-conflict"
        assert submit(db, replace(a, cents=1991)) == "order-mismatch"
        assert submit(db, replace(a, currency="USD")) == "order-mismatch"
        assert submit(db, replace(a, merchant="other-shop")) == "order-mismatch"
        assert submit(db, replace(a, provider="other-pay")) == "order-mismatch"
        assert submit(db, replace(a, trade_id="")) == "invalid-input"
        assert submit(db, replace(a, cents=1990.0)) == "invalid-input"
        assert totals(db) == (1, 2, 1, 1)
        print("PASS T1: A PAID, B PENDING, 2 notices, 1 outbox; replay returns ACCEPTED")

        second = event("A", "n4", "T2")
        assert record(db, second) == "REVIEW"
        assert record(db, replace(second, event_id="n5")) == "same-trade:REVIEW"
        assert record(db, second) == "same-event:REVIEW"
        assert totals(db) == (2, 4, 1, 1)
        closed = event("C", "nc", "TC")
        assert record(db, closed) == "REVIEW"
        assert record(db, replace(closed, event_id="nc2")) == "same-trade:REVIEW"
        assert submit(db, replace(closed, order_id="B", event_id="nc3")) == "trade-conflict"
        assert totals(db) == (3, 6, 1, 1)

        d, e = event("D", "nd", "T3"), event("E", "ne", "T3")
        race(config, db, d, e, "INSERT INTO pay_trade", "ACCEPTED", rollback=True)
        assert totals(db) == (4, 7, 2, 2)
        assert submit(db, d) == "trade-conflict"
        f, g = event("F", "nf", "T4"), event("G", "nf", "T5")
        # G has tentatively claimed T5 while waiting for F's notice. H needs T5.
        h1, h2 = event("H", "nh", "T5"), event("H", "nh2", "T7")
        race(config, db, f, g, "INSERT INTO pay_notice", "event-conflict", waiting=h1)
        assert totals(db) == (5, 8, 3, 3)
        assert not db.execute("SELECT 1 FROM pay_trade WHERE trade_id='T5'").fetchall()
        # Retry H with exactly the original IDs, now competing with a second payment.
        race(config, db, h1, h2, "FOR UPDATE", "REVIEW")
        assert totals(db) == (7, 10, 4, 4)
        assert record(db, h1) == "same-event:ACCEPTED"
        print("PASS H/nh/T5 retry: accepted once after G rolled back, T7 for review")

        # Same raw IDs under two other contracts must remain independent.
        assert record(db, replace(a, order_id="M", merchant="other-shop")) == "ACCEPTED"
        assert record(db, replace(a, order_id="P", provider="other-pay")) == "ACCEPTED"

    with psycopg.connect(**config, autocommit=True) as db:
        assert totals(db) == (9, 12, 6, 6)
        assert db.execute("SELECT id, status FROM sale_order WHERE status <> 'PAID' ORDER BY id").fetchall() == [
            ("B", "PENDING"), ("C", "CLOSED"), ("D", "PENDING"), ("G", "PENDING")]
        assert db.execute("""
            SELECT order_id, trade_id FROM pay_trade WHERE outcome = 'REVIEW' ORDER BY order_id
        """).fetchall() == [("A", "T2"), ("C", "TC"), ("H", "T7")]
        assert db.execute("""
            SELECT order_id, trade_id FROM pay_outbox
            JOIN pay_trade USING (provider, merchant, trade_id, order_id)
            WHERE outcome = 'ACCEPTED' ORDER BY order_id
        """).fetchall() == [("A", "T1"), ("E", "T3"), ("F", "T4"),
                            ("H", "T5"), ("M", "T1"), ("P", "T1")]
        print("PASS reconnect: notices=12 trades=9 outbox=6 review=A/T2,C/TC,H/T7; C CLOSED")
