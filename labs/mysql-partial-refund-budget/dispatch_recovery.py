"""Verify local durable dispatch. No live or mock payment transport is used."""
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
import signal
import sys
import time

import pymysql
from run_lab import (Evidence, apply_evidence, lock_payment, note_unknown, perform,
                     request_row, reserve, totals, transaction)
from verify import interrupt, main

HERE = Path(__file__).parent


def enqueue(cur, payment, key, amount):
    result = reserve(cur, payment, key, amount)
    if result[0] == "created":
        cur.execute("INSERT INTO refund_dispatch(payment_id,request_key) VALUES (%s,%s)", (payment, key))
    return result


def lock_task(cur, payment, key):
    # Match the refund ledger's lock order, even when only the task changes.
    if lock_payment(cur, payment) is None:
        return None
    cur.execute("""SELECT phase,generation,lease_until FROM refund_dispatch
                WHERE payment_id=%s AND request_key=%s FOR UPDATE""", (payment, key))
    return cur.fetchone()


def db_time(cur):
    # Separate statement *after* lock acquisition. CURRENT_TIMESTAMP is the start of its statement.
    cur.execute("SELECT UTC_TIMESTAMP(6)")
    return cur.fetchone()[0]


def claim(cur, payment, key, lease_ms, *, clock=db_time):
    task = lock_task(cur, payment, key)
    if not task or task[0] == "DONE":
        return ("nothing",)
    phase, generation, expiry = task
    now = clock(cur)
    if expiry is not None and expiry > now:
        return ("busy",)

    ref = request_row(cur, payment, key)[2]
    if phase == "FIRST_SEND":
        # Atomically retire send eligibility BEFORE returning it to the caller.
        assert note_unknown(cur, payment, key)
    cur.execute("""UPDATE refund_dispatch SET phase='CHECK',generation=%s,lease_until=%s
                WHERE payment_id=%s AND request_key=%s""",
                (generation+1, now+timedelta(milliseconds=lease_ms), payment, key))
    return ("send_original" if phase == "FIRST_SEND" else "query_original", generation+1, ref)


def finish(cur, payment, key, generation, evidence=None, *, clock=db_time):
    task = lock_task(cur, payment, key)
    if (not task or task[0] != "CHECK" or task[1] != generation
            or task[2] is None or task[2] <= clock(cur)):
        return "stale"
    if evidence is None:
        # No terminal evidence: release this worker lease, NOT refund budget.
        cur.execute("""UPDATE refund_dispatch SET lease_until=NULL
                    WHERE payment_id=%s AND request_key=%s""", (payment, key))
        return "still_unknown"
    result = apply_evidence(cur, payment, key, evidence)
    if result not in ("applied", "duplicate"):
        return result
    cur.execute("""UPDATE refund_dispatch SET phase='DONE',lease_until=NULL
                WHERE payment_id=%s AND request_key=%s""", (payment, key))
    return "done"


def run(config, _data, *, expected_version="8.0.46"):
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        assert cur.execute("SELECT VERSION()") == 1 and cur.fetchone() == (expected_version,)
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE refund_dispatch_lab")
    cfg = dict(config, database="refund_dispatch_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as obs:
        for source in ("schema.sql", "dispatch-schema.sql"):
            for ddl in (HERE / source).read_text().split(";"):
                if ddl.strip():
                    obs.execute(ddl)
        obs.execute("INSERT INTO captured_payment VALUES(1,'test-trade','CNY',9999),(2,'other','CNY',9999)")

        # Cutpoint 1: no commit at enqueue, neither a ghost task nor a held budget.
        try:
            with transaction(cfg) as cur:
                assert enqueue(cur, 1, b"A", 6000)[0] == "created"
                raise RuntimeError("fixture rollback")
        except RuntimeError as err:
            assert str(err) == "fixture rollback"
        assert totals(obs, 1) == (0, 0)
        assert perform(cfg, claim, 1, b"A", 1500) == ("nothing",)
        assert perform(cfg, enqueue, 1, b"A", 6000) == ("created", "HELD", b"p1-A")
        assert perform(cfg, enqueue, 1, b"A", 6000) == ("replay", "HELD", b"p1-A")

        # Cutpoint 2: process stops after committing the first-send admission with no recorded result.
        first = perform(cfg, claim, 1, b"A", 1500)
        assert first == ("send_original", 1, b"p1-A"), first
        assert perform(cfg, claim, 1, b"A", 5000) == ("busy",)
        assert perform(cfg, enqueue, 1, b"B", 4000) == ("over_budget",)
        assert request_row(obs, 1, b"A") == (6000, "UNKNOWN", b"p1-A")

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            other = perform(cfg, claim, 1, b"A", 5000)
            if other != ("busy",):
                break
            time.sleep(.03)
        assert other == ("query_original", 2, b"p1-A"), other
        success = Evidence(b"test-trade", "CNY", b"p1-A", 6000, "SUCCEEDED")
        assert perform(cfg, finish, 1, b"A", first[1], success) == "stale"
        assert perform(cfg, finish, 1, b"A", other[1], replace(success, amount=5999)) == "needs_reconciliation"
        assert perform(cfg, finish, 1, b"A", other[1]) == "still_unknown"
        assert totals(obs, 1) == (6000, 0)
        assert perform(cfg, enqueue, 1, b"B", 4000) == ("over_budget",)
        assert perform(cfg, claim, 1, b"A", 5000) == ("query_original", 3, b"p1-A")
        assert perform(cfg, finish, 1, b"A", 3, success) == "done"
        assert perform(cfg, finish, 1, b"A", 3, success) == "stale"
        assert perform(cfg, claim, 1, b"A", 5000) == ("nothing",)
        assert totals(obs, 1) == (0, 6000)
        assert perform(cfg, enqueue, 1, b"C", 3999)[0] == "created"
        assert totals(obs, 1) == (3999, 6000)

        # Distinct path: a matching terminal rejection does release the hold once.
        assert perform(cfg, enqueue, 2, b"A", 6000)[0] == "created"
        assert perform(cfg, claim, 2, b"A", 5000) == ("send_original", 1, b"p2-A")
        reject = Evidence(b"other", "CNY", b"p2-A", 6000, "REJECTED")
        assert perform(cfg, finish, 2, b"A", 1, reject) == "done"
        assert perform(cfg, finish, 2, b"A", 1, reject) == "stale"
        assert totals(obs, 2) == (0, 0)
        assert perform(cfg, enqueue, 2, b"B", 4000)[0] == "created"
        print(f"MySQL {expected_version} TLS: rolled-back enqueue leaves no hold or task")
        print("SEND -> expired -> QUERY same p1-A; old generation fenced; unknown still holds 6000, 4000 blocked")
        print("Terminal success books 6000, leaves 3999; separate terminal rejection releases 6000 once")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
