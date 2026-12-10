"""Disposable MySQL fixture; grants are rows, not calls to a reward service."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
import signal
import sys
import time

import pymysql

from verify import interrupt, main


STEP = 10
REWARDS = (("badge", 1), ("points", 5))
TASK_RUN = 900


class InjectedFailure(Exception):
    pass


def claim(cfg, member, request_id, expected_round, *, legacy=False, after_lock=None, fail=False):
    """Test controls: legacy ignores intent; fail raises after the first grant."""
    scope = (member, TASK_RUN)
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.begin()
        try:
            c.execute("SELECT accrued,next_round FROM lab_reward.progress "
                      "WHERE member_id=%s AND task_run_id=%s FOR UPDATE", scope)
            accrued, next_round = c.fetchone()
            if after_lock:
                after_lock()
            if not legacy:
                c.execute("SELECT round_no,reply_progress,reply_next_target "
                          "FROM lab_reward.claim_receipt "
                          "WHERE member_id=%s AND task_run_id=%s AND request_id=%s",
                          (*scope, request_id))
                receipt = c.fetchone()
                if receipt:
                    db.rollback()
                    return receipt if receipt[0] == expected_round else "KEY_CONFLICT"
                if expected_round != next_round:
                    db.rollback()
                    return "STALE_ROUND"
            if accrued < next_round * STEP:
                db.rollback()
                return "NOT_READY"

            for reward_code, units in REWARDS:
                c.execute("INSERT INTO lab_reward.grant_ledger VALUES (%s,%s,%s,%s,%s)",
                          (*scope, next_round, reward_code, units))
                if fail:
                    raise InjectedFailure("after first grant")
            c.execute("UPDATE lab_reward.progress SET next_round=next_round+1 "
                      "WHERE member_id=%s AND task_run_id=%s", scope)
            reply = (next_round, accrued, (next_round + 1) * STEP)
            if not legacy:
                c.execute("INSERT INTO lab_reward.claim_receipt VALUES (%s,%s,%s,%s,%s,%s)",
                          (*scope, request_id, *reply))
            db.commit()
            return reply
        except BaseException:
            db.rollback()
            raise


def state(cfg, member):
    scope = (member, TASK_RUN)
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("SELECT accrued,next_round FROM lab_reward.progress "
                  "WHERE member_id=%s AND task_run_id=%s", scope)
        accrued, next_round = c.fetchone()
        c.execute("SELECT round_no,reward_code,units FROM lab_reward.grant_ledger "
                  "WHERE member_id=%s AND task_run_id=%s ORDER BY round_no,reward_code", scope)
        ledger = c.fetchall()
        c.execute("SELECT request_id,round_no FROM lab_reward.claim_receipt "
                  "WHERE member_id=%s AND task_run_id=%s ORDER BY request_id", scope)
        return (accrued, next_round * STEP), ledger, c.fetchall()


def wait_for_progress_lock(cfg):
    deadline = time.monotonic() + 6
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        while time.monotonic() < deadline:
            c.execute("SELECT 1 FROM performance_schema.data_lock_waits w "
                      "JOIN performance_schema.data_locks l "
                      "ON l.ENGINE=w.ENGINE AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID "
                      "WHERE l.OBJECT_SCHEMA='lab_reward' AND l.OBJECT_NAME='progress' LIMIT 1")
            if c.fetchone():
                return
            time.sleep(0.03)
    raise AssertionError("expected an actual InnoDB progress-row wait")


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("CREATE DATABASE lab_reward")
        for statement in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if statement.strip():
                c.execute(statement)
        c.executemany("INSERT INTO lab_reward.progress VALUES (%s,%s,%s,1)",
                      [(i, TASK_RUN, accrued) for i, accrued in enumerate((110, 110, 110, 9), 1)])
        c.execute("SELECT VERSION()")
        print("MySQL", c.fetchone()[0], flush=True)

    round1 = ((1, "badge", 1), (1, "points", 5))
    both = round1 + ((2, "badge", 1), (2, "points", 5))
    claim(cfg, 1, b"first", 1, legacy=True)  # Intentionally discard the committed response.
    assert state(cfg, 1) == ((110, 20), round1, ())
    assert claim(cfg, 1, b"first", 1, legacy=True) == (2, 110, 30)
    assert state(cfg, 1) == ((110, 30), both, ())
    print("legacy: unique grant rows still let one retry claim rounds 1 and 2 (110/30)")

    claim(cfg, 2, b"first", 1)  # Same post-commit discarded-response simulation.
    first_only = ((110, 20), round1, ((b"first", 1),))
    assert state(cfg, 2) == first_only
    assert claim(cfg, 2, b"first", 1) == (1, 110, 20)
    assert claim(cfg, 2, b"first", 2) == "KEY_CONFLICT"
    assert claim(cfg, 2, b"new-stale", 1) == "STALE_ROUND"
    assert state(cfg, 2) == first_only

    try:
        claim(cfg, 2, b"second", 2, fail=True)
    except InjectedFailure:
        pass
    else:
        raise AssertionError("expected injected failure")
    assert state(cfg, 2) == first_only
    assert claim(cfg, 2, b"second", 2) == (2, 110, 30)
    assert claim(cfg, 2, b"first", 1) == (1, 110, 20)
    assert state(cfg, 2) == ((110, 30), both, ((b"first", 1), (b"second", 2)))
    print("fixed: same key replays 110/20; intentional round 2 advances to 110/30")
    print("atomic: injected failure after first reward left no partial grant, receipt or advance")

    held, release = Event(), Event()

    def hold_first():
        held.set()
        if not release.wait(8):
            raise TimeoutError("fixture did not release first contender")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(claim, cfg, 3, b"left", 1, after_lock=hold_first)
        try:
            assert held.wait(3)
            other = pool.submit(claim, cfg, 3, b"right", 1)
            wait_for_progress_lock(cfg)
        finally:
            release.set()
        assert first.result(timeout=5) == (1, 110, 20)
        assert other.result(timeout=5) == "STALE_ROUND"
    assert state(cfg, 3) == ((110, 20), round1, ((b"left", 1),))
    assert claim(cfg, 4, b"early", 1) == "NOT_READY"
    assert state(cfg, 4) == ((9, 10), (), ())
    print("real lock wait: two keys for round 1 produced one claim; 9/10 produced none")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(arg) for arg in sys.argv[1:]), exercise=exercise)
