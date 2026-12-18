"""The only evidence sources here are synthetic fixtures; never call a payment API."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
import re
import signal
import sys
import time

import pymysql
from verify import interrupt, main

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Evidence:
    trade: bytes
    currency: str
    provider_ref: bytes
    amount: int
    outcome: str


@contextmanager
def transaction(cfg):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.begin()
        try:
            yield cur
            db.commit()
        except BaseException:
            db.rollback()
            raise


def lock_payment(cur, payment_id):
    cur.execute("SELECT channel_trade,currency,paid_cent FROM captured_payment "
                "WHERE payment_id=%s FOR UPDATE", (payment_id,))
    return cur.fetchone()


def totals(cur, payment_id):
    cur.execute("""SELECT COALESCE(SUM(CASE WHEN state IN ('HELD','UNKNOWN') THEN amount_cent END),0),
                          COALESCE(SUM(CASE WHEN state='SUCCEEDED' THEN amount_cent END),0)
                   FROM refund_request WHERE payment_id=%s""", (payment_id,))
    return tuple(int(amount) for amount in cur.fetchone())


def request_row(cur, payment, key):
    cur.execute("""SELECT amount_cent,state,provider_ref FROM refund_request
                   WHERE payment_id=%s AND request_key=%s""", (payment, key))
    return cur.fetchone()


def reserve(cur, payment, key, amount):
    if type(amount) is not int or amount <= 0 or not re.fullmatch(rb"[A-Za-z0-9_-]{1,32}", key):
        raise ValueError("positive integer cents and a stable request key are required")
    root = lock_payment(cur, payment)
    if root is None:
        return ("missing_payment",)
    row = request_row(cur, payment, key)
    if row is not None:
        if row[0] != amount:
            return ("conflict",)
        return ("replay", row[1], row[2])
    # Payment lock held. A local return key never becomes a provider reference,
    # even after warehouse refusal or a retry through the dispatch entry point.
    cur.execute("SELECT 1 FROM zero_cash_return WHERE payment_id=%s AND request_key=%s",
                (payment, key))
    if cur.fetchone():
        return ("conflict",)
    held, refunded = totals(cur, payment)
    if amount > root[2] - held - refunded:
        return ("over_budget",)
    # Only a fixture ID format; production uses its provider's scope, length and immutable IDs.
    ref = f"p{payment}-".encode("ascii") + key
    cur.execute("INSERT INTO refund_request VALUES (%s,%s,%s,%s,'HELD')",
                (payment, key, ref, amount))
    return ("created", "HELD", ref)


def note_unknown(cur, payment, key):
    if lock_payment(cur, payment) is None:
        return False
    return cur.execute("""UPDATE refund_request SET state='UNKNOWN'
                          WHERE payment_id=%s AND request_key=%s AND state='HELD'""",
                       (payment, key)) == 1


def apply_evidence(cur, payment, key, evidence):
    """Call only after the adapter authenticates an authoritative, terminal outcome."""
    root = lock_payment(cur, payment)
    row = request_row(cur, payment, key) if root else None
    if not row or evidence.outcome not in ("SUCCEEDED", "REJECTED"):
        return "needs_reconciliation"
    amount, current, ref = row
    if (evidence.trade, evidence.currency, evidence.provider_ref, evidence.amount) != (
            root[0], root[1], ref, amount):
        return "needs_reconciliation"
    if current == evidence.outcome:
        return "duplicate"
    if current not in ("HELD", "UNKNOWN"):
        return "needs_reconciliation"
    # An optimized Python worker skips assert statements, including any SQL inside.
    changed = cur.execute("""UPDATE refund_request SET state=%s
                             WHERE payment_id=%s AND request_key=%s AND state IN ('HELD','UNKNOWN')""",
                          (evidence.outcome, payment, key))
    if changed != 1:
        raise RuntimeError("cash request changed outside the payment lock")
    return "applied"


def perform(cfg, fn, *args):
    with transaction(cfg) as cur:
        return fn(cur, *args)


def wait_on_payment(observer, owner, waiter):
    until = time.monotonic() + 4
    while time.monotonic() < until:
        observer.execute("""SELECT 1 FROM performance_schema.data_lock_waits AS w
            JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
            JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
            JOIN performance_schema.data_locks r
              ON r.ENGINE=w.ENGINE AND r.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
            WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s AND r.OBJECT_SCHEMA=DATABASE()
              AND r.OBJECT_NAME='captured_payment' AND r.INDEX_NAME='PRIMARY'""", (waiter, owner))
        if observer.fetchone():
            print("real InnoDB wait on captured_payment.PRIMARY")
            return
        time.sleep(.02)
    raise AssertionError("no wait on the shared captured payment")


def run(config, _data, *, expected_version="8.0.46"):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        cur.execute("SELECT VERSION(),@@default_storage_engine")
        assert cur.fetchone() == (expected_version, "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE refund_budget_lab")
    cfg = dict(config, database="refund_budget_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as obs:
        for ddl in (HERE / "schema.sql").read_text().split(";"):
            if ddl.strip():
                obs.execute(ddl)
        obs.execute("INSERT INTO captured_payment VALUES (1,'test-trade','CNY',9999)")

        def contender(ready):
            with transaction(cfg) as cur:
                cur.execute("SELECT CONNECTION_ID()")
                ready.set_result(cur.fetchone()[0])
                return reserve(cur, 1, b"other-line", 4000)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction(cfg) as cur:
                a = reserve(cur, 1, b"line-one", 6000)
                assert a == ("created", "HELD", b"p1-line-one")
                cur.execute("SELECT CONNECTION_ID()")
                owner = cur.fetchone()[0]
                ready = Future()
                rival = pool.submit(contender, ready)
                wait_on_payment(obs, owner, ready.result(timeout=4))
                assert totals(obs, 1) == (0, 0), "uncommitted hold was visible"
            assert rival.result(timeout=8) == ("over_budget",)
        assert totals(obs, 1) == (6000, 0)
        assert perform(cfg, note_unknown, 1, b"line-one")
        assert perform(cfg, reserve, 1, b"line-one", 6000) == ("replay", "UNKNOWN", a[2])
        assert perform(cfg, reserve, 1, b"line-one", 5999) == ("conflict",)
        assert perform(cfg, reserve, 1, b"other-line", 4000) == ("over_budget",)

        evidence = Evidence(b"test-trade", "CNY", a[2], 6000, "SUCCEEDED")
        for bad in (replace(evidence, amount=5999), replace(evidence, currency="USD"),
                    replace(evidence, provider_ref=b"wrong"), replace(evidence, trade=b"other"),
                    replace(evidence, outcome="PROCESSING")):
            assert perform(cfg, apply_evidence, 1, b"line-one", bad) == "needs_reconciliation"
        assert totals(obs, 1) == (6000, 0)
        assert perform(cfg, apply_evidence, 1, b"line-one", evidence) == "applied"
        assert perform(cfg, apply_evidence, 1, b"line-one", evidence) == "duplicate"
        assert not perform(cfg, note_unknown, 1, b"line-one")
        assert totals(obs, 1) == (0, 6000)
        assert perform(cfg, reserve, 1, b"other-line", 4000) == ("over_budget",)

        class Injected(Exception):
            pass

        try:
            with transaction(cfg) as cur:
                assert reserve(cur, 1, b"fail-write", 3999)[0] == "created"
                raise Injected
        except Injected:
            pass
        assert request_row(obs, 1, b"fail-write") is None and totals(obs, 1) == (0, 6000)

        b = perform(cfg, reserve, 1, b"line-two", 3999)
        assert b == ("created", "HELD", b"p1-line-two")
        assert perform(cfg, note_unknown, 1, b"line-two")
        assert perform(cfg, reserve, 1, b"extra-cent", 1) == ("over_budget",)
        rejected = Evidence(b"test-trade", "CNY", b[2], 3999, "REJECTED")
        assert perform(cfg, apply_evidence, 1, b"line-two", rejected) == "applied"
        assert perform(cfg, apply_evidence, 1, b"line-two", rejected) == "duplicate"
        assert perform(cfg, reserve, 1, b"line-two", 3999) == ("replay", "REJECTED", b[2])
        assert perform(cfg, apply_evidence, 1, b"line-two",
                       replace(rejected, outcome="SUCCEEDED")) == "needs_reconciliation"
        assert totals(obs, 1) == (0, 6000)
        c = perform(cfg, reserve, 1, b"approved-new-attempt", 3999)
        assert c[0] == "created"
        assert perform(cfg, apply_evidence, 1, b"approved-new-attempt",
                       replace(rejected, provider_ref=c[2], outcome="SUCCEEDED")) == "applied"
        assert totals(obs, 1) == (0, 9999)
        assert perform(cfg, reserve, 1, b"extra-cent", 1) == ("over_budget",)
        obs.execute("SELECT state,amount_cent FROM refund_request WHERE payment_id=1 ORDER BY request_key")
        assert obs.fetchall() == (("SUCCEEDED", 3999), ("SUCCEEDED", 6000), ("REJECTED", 3999))
    print("PASS: payment 9999; simultaneous 6000 vs 4000; only 6000 held")
    print("PASS: unknown holds budget; stable ID replays; wrong and contrary evidence does not mutate")
    print("PASS: rollback clears hold; terminal rejection frees 3999; final confirmed 9999, no extra cent")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    assert len(sys.argv) == 4
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
