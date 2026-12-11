"""Bounded refund query scheduling and same-ID review. No provider connection."""
from contextlib import closing
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
import signal
import sys

import pymysql
from dispatch_recovery import claim, db_time, enqueue, finish, lock_task
from run_lab import Evidence, perform, request_row, totals
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
MAX_QUERIES = 3
SEND_CHECK_DELAY = 30


def candidates(cur, now, limit, *, phase="CHECK"):
    # Scan read only proposes candidates. Claim still validates the current row.
    cur.execute("""
        SELECT payment_id,request_key FROM refund_dispatch
        WHERE phase=%s AND review_at IS NULL
          AND (lease_until IS NULL OR lease_until<=%s)
          AND (next_check_at IS NULL OR next_check_at<=%s)
        ORDER BY next_check_at, payment_id, request_key LIMIT %s
    """, (phase, now, now, limit))
    return cur.fetchall()


def retry_state(cur, payment, key):
    cur.execute("""
        SELECT query_attempts,next_check_at,review_at FROM refund_dispatch
        WHERE payment_id=%s AND request_key=%s FOR UPDATE
    """, (payment, key))
    return cur.fetchone()


def hold_for_review(cur, payment, key, now):
    # This is a scheduler state, never a ledger rejection/release.
    cur.execute("""
        UPDATE refund_dispatch SET review_at=%s, lease_until=NULL, next_check_at=NULL
        WHERE payment_id=%s AND request_key=%s
    """, (now, payment, key))


def claim_due(cur, payment, key, lease_ms, *, clock=db_time, review=False):
    task = lock_task(cur, payment, key)
    if not task or task[0] == "DONE":
        return ("nothing",)
    phase, _, expiry = task
    now = clock(cur)
    if expiry is not None and expiry > now:
        return ("busy",)
    attempts, due, review_at = retry_state(cur, payment, key)
    if review:
        if review_at is None or phase != "CHECK":
            return ("not_in_review",)
    elif review_at is not None:
        return ("review",)
    elif due is not None and due > now:
        return ("not_due",)
    elif phase == "CHECK" and attempts >= MAX_QUERIES:
        # Covers a Worker retrying the last lease but crashing before finish.
        hold_for_review(cur, payment, key, now)
        return ("review",)

    claimed = claim(cur, payment, key, lease_ms, clock=lambda _: now)
    if not review:
        count = attempts + int(claimed[0] == "query_original")
        # Persist a minimum wait even if this worker never records a result.
        # Once the last lease expires, the next scan can put it in review.
        retry_floor = (now + timedelta(seconds=SEND_CHECK_DELAY * 2**count)
                       if count < MAX_QUERIES else None)
        cur.execute("""
            UPDATE refund_dispatch SET query_attempts=%s,next_check_at=%s
            WHERE payment_id=%s AND request_key=%s
        """, (count, retry_floor, payment, key))
    return claimed


def conclude_attempt(cur, payment, key, generation, *, evidence=None, clock=db_time):
    task = lock_task(cur, payment, key)
    now = clock(cur)
    if (task is None or task[0] != "CHECK" or task[1] != generation
            or task[2] is None or task[2] <= now):
        return "stale"
    if evidence is not None:
        result = finish(cur, payment, key, generation, evidence, clock=lambda _: now)
        if result == "done":
            return result
        # Amount/identity conflict is not a provisional network failure. Preserve
        # the original ledger and stop the automated scan for manual reconciliation.
        hold_for_review(cur, payment, key, now)
        return "evidence_review"

    attempts, _, review_at = retry_state(cur, payment, key)
    if review_at is not None:
        cur.execute("""
            UPDATE refund_dispatch SET lease_until=NULL WHERE payment_id=%s AND request_key=%s
        """, (payment, key))
        return "review"
    if attempts >= MAX_QUERIES:
        hold_for_review(cur, payment, key, now)
        return "review"
    due = now + timedelta(seconds=SEND_CHECK_DELAY * 2**attempts)
    cur.execute("""
        UPDATE refund_dispatch SET lease_until=NULL,next_check_at=%s
        WHERE payment_id=%s AND request_key=%s
    """, (due, payment, key))
    return "deferred"


def run(config, _data):
    with closing(pymysql.connect(**config)) as root, root.cursor() as cur:
        cur.execute("SELECT VERSION(),@@bind_address")
        assert cur.fetchone() == ("8.0.46", "127.0.0.1")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE refund_retry_lab")
    cfg = dict(config, database="refund_retry_lab")
    epoch = datetime.fromisoformat("2026-12-11 20:00:00")
    lease_ms = 10000

    def at(s):
        return epoch + timedelta(seconds=s)

    def try_claim(payment, s, *, review=False):
        return perform(cfg, partial(claim_due, clock=lambda _: at(s), review=review), payment, b"A", lease_ms)

    def conclude(payment, generation, s, evidence=None):
        return perform(cfg, partial(conclude_attempt, evidence=evidence, clock=lambda _: at(s)),
                       payment, b"A", generation)

    def verified(payment, amount, state):
        return Evidence(f"trade-{payment}".encode(), "CNY", f"p{payment}-A".encode(), amount, state)

    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        for name in ("schema.sql", "dispatch-schema.sql", "retry-schema.sql"):
            for stmt in filter(str.strip, (HERE / name).read_text().split(";")):
                cur.execute(stmt)
        cur.executemany("INSERT INTO captured_payment VALUES (%s,%s,'CNY',9999)",
                        [(i, f"trade-{i}") for i in (1, 2, 3, 4)])
        for i in (1, 2, 3, 4):
            assert perform(cfg, enqueue, i, b"A", 6000)[0] == "created"

        assert try_claim(1, 0) == ("send_original", 1, b"p1-A")
        assert conclude(1, 1, 1) == "deferred"
        assert try_claim(1, 30) == ("not_due",)
        assert (1, b"A") not in candidates(cur, at(30), 20)
        assert (2, b"A") in candidates(cur, at(30), 20, phase="FIRST_SEND")
        assert try_claim(2, 30) == ("send_original", 1, b"p2-A")
        assert conclude(2, 1, 31, verified(2, 6000, "SUCCEEDED")) == "done"
        assert totals(cur, 2) == (0, 6000)

        assert (1, b"A") in candidates(cur, at(31), 20)
        assert try_claim(1, 31) == ("query_original", 2, b"p1-A")
        assert try_claim(1, 31) == ("busy",)
        assert conclude(1, 1, 32) == "stale"
        assert conclude(1, 2, 32) == "deferred"   # 60 seconds: due at t92.
        assert try_claim(1, 91) == ("not_due",)
        assert try_claim(1, 92) == ("query_original", 3, b"p1-A")
        assert conclude(1, 3, 93) == "deferred"   # 120 seconds: due at t213.
        assert try_claim(1, 212) == ("not_due",)
        assert try_claim(1, 213) == ("query_original", 4, b"p1-A")
        assert conclude(1, 4, 214) == "review"
        assert (1, b"A") not in candidates(cur, at(1000), 20)
        assert try_claim(1, 1000) == ("review",)
        assert request_row(cur, 1, b"A") == (6000, "UNKNOWN", b"p1-A")
        assert totals(cur, 1) == (6000, 0)
        assert perform(cfg, enqueue, 1, b"B", 4000) == ("over_budget",)
        print("query due at 31/92/213; review after third; same 6000 hold, 4000 refused; unrelated payment succeeds")

        assert try_claim(1, 1001, review=True) == ("query_original", 5, b"p1-A")
        assert conclude(1, 4, 1002, verified(1, 6000, "SUCCEEDED")) == "stale"
        assert conclude(1, 5, 1002, verified(1, 5999, "SUCCEEDED")) == "evidence_review"
        assert totals(cur, 1) == (6000, 0)
        assert try_claim(1, 1003, review=True) == ("query_original", 6, b"p1-A")
        assert conclude(1, 6, 1004, verified(1, 6000, "SUCCEEDED")) == "done"
        assert conclude(1, 6, 1004, verified(1, 6000, "SUCCEEDED")) == "stale"
        assert totals(cur, 1) == (0, 6000)
        assert perform(cfg, enqueue, 1, b"C", 3999)[0] == "created"
        print("manual same-reference probe: stale and 5999 rejected; verified 6000 books once; 3999 remains")

        # Lease expires without any recorded outcome on all three attempts.
        assert try_claim(3, 0) == ("send_original", 1, b"p3-A")
        for s, generation in ((30, 2), (90, 3), (210, 4)):
            assert try_claim(3, s - 1) == ("not_due",)
            assert try_claim(3, s) == ("query_original", generation, b"p3-A")
        assert try_claim(3, 219) == ("busy",)
        assert (3, b"A") in candidates(cur, at(220), 20)
        assert try_claim(3, 220) == ("review",)
        assert (3, b"A") not in candidates(cur, at(221), 20)
        assert totals(cur, 3) == (6000, 0)
        print("last QUERY lease expires before any result: next scan escalates with hold intact")

        assert try_claim(4, 0, review=True) == ("not_in_review",)
        assert try_claim(4, 0) == ("send_original", 1, b"p4-A")
        assert conclude(4, 1, 1, verified(4, 5999, "REJECTED")) == "evidence_review"
        assert totals(cur, 4) == (6000, 0)
        assert try_claim(4, 2, review=True) == ("query_original", 2, b"p4-A")
        assert conclude(4, 2, 3, verified(4, 6000, "REJECTED")) == "done"
        assert totals(cur, 4) == (0, 0)
        print("distinct terminal rejection only: hold released once after verified matching result")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=run)
