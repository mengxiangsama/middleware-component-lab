"""MySQL exercises: namespace collision, concurrent redelivery and rollback."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from progress import apply, apply_locked, transaction
from verify import interrupt, main

LAB = Path(__file__).resolve().parent
MALL, DRAW = b"mall-paid-v1", b"draw-finished-v1"
TASK_A, TASK_B, TASK_C = (1, 9, 101), (1, 9, 102), (1, 9, 103)


def exec_sql(conn, sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def state(conn, scope):
    q = "WHERE tenant_id=%s AND member_id=%s AND task_instance_id=%s"
    progress = exec_sql(conn, "SELECT progress_units FROM task_progress " + q, scope)
    receipts = exec_sql(conn, "SELECT producer,event_id,delta,progress_after FROM progress_receipt " +
                        q + " ORDER BY producer,event_id", scope)
    rounds = exec_sql(conn, "SELECT round_no FROM unlocked_round " + q + " ORDER BY round_no", scope)
    return progress[0][0], receipts, tuple(n for n, in rounds)


class InterruptedBeforeCommit(Exception):
    pass


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as observer:
        assert exec_sql(observer, "SELECT VERSION()") == (("8.0.46",),)
        assert exec_sql(observer, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        exec_sql(observer, "CREATE DATABASE task_progress_fixture")
        exec_sql(observer, "USE task_progress_fixture")
        for stmt in filter(str.strip, (LAB / "schema.sql").read_text().split(";")):
            exec_sql(observer, stmt)
        for scope in (TASK_A, TASK_B, TASK_C):
            exec_sql(observer, "INSERT INTO task_progress VALUES (%s,%s,%s,0,10)", scope)

        # Concrete counterexamples: application ignores duplicate bare IDs;
        # nullable producer admits all four same-key rows in MySQL.
        exec_sql(observer, "CREATE TABLE bare (event_id BIGINT PRIMARY KEY, delta INT) ENGINE=InnoDB")
        exec_sql(observer, """CREATE TABLE nullable_key (producer VARBINARY(32) NULL,
                 event_id BIGINT NOT NULL, delta INT, UNIQUE(producer,event_id)) ENGINE=InnoDB""")
        for delta in (6, 5, 6, 5):
            exec_sql(observer, "INSERT IGNORE INTO bare VALUES (42,%s)", (delta,))
            exec_sql(observer, "INSERT INTO nullable_key VALUES (NULL,42,%s)", (delta,))
        assert exec_sql(observer, "SELECT count(*),sum(delta) FROM bare") == ((1, 6),)
        assert exec_sql(observer, "SELECT count(*),sum(delta) FROM nullable_key") == ((4, 22),)
        print("bad dedup controls: bare ID=6; nullable UNIQUE=22 (incorrectly unlocks 2 rounds)")

        config = dict(cfg, database="task_progress_fixture")
        waiting = Queue()

        def redelivery():
            with closing(pymysql.connect(**config)) as duplicate:
                exec_sql(duplicate, "SET SESSION innodb_lock_wait_timeout=8")
                exec_sql(duplicate, "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                with transaction(duplicate):
                    assert state(duplicate, TASK_A) == (0, (), ())
                    waiting.put(exec_sql(duplicate, "SELECT CONNECTION_ID()")[0][0])
                    return apply_locked(duplicate, TASK_A, MALL, b"42", 6)

        with closing(pymysql.connect(**config)) as writer, ThreadPoolExecutor(max_workers=1) as workers:
            with transaction(writer):
                assert apply_locked(writer, TASK_A, MALL, b"42", 6) == ("APPLIED", 6)
                blocker = exec_sql(writer, "SELECT CONNECTION_ID()")[0][0]
                future = workers.submit(redelivery)
                waiter = waiting.get(timeout=4)
                end = time.monotonic() + 5
                while not exec_sql(observer, """
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
                        AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    WHERE a.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                      AND l.OBJECT_SCHEMA='task_progress_fixture' AND l.OBJECT_NAME='task_progress'
                    """, (waiter, blocker)):
                    assert not future.done() and time.monotonic() < end, "no observed task-row wait"
                    time.sleep(0.025)
                assert state(observer, TASK_A) == (0, (), ())
            assert future.result(timeout=5) == ("REPLAY", 6)

            assert apply(writer, TASK_A, DRAW, b"42", 5) == ("APPLIED", 11)
            assert apply(writer, TASK_A, DRAW, b"42", 5) == ("REPLAY", 11)
            assert apply(writer, TASK_A, MALL, b"42", 6) == ("REPLAY", 6)
            assert apply(writer, TASK_A, MALL, b"42", 7) == ("REVIEW_CHANGED_DELTA", None)
            assert apply(writer, TASK_A, None, b"42", 5) == ("REVIEW_INVALID_IDENTITY", None)
            assert apply(writer, TASK_A, MALL, b"", 5) == ("REVIEW_INVALID_IDENTITY", None)
            assert state(observer, TASK_A) == (11, ((DRAW,b"42",5,11),(MALL,b"42",6,6)), (1,))
            assert exec_sql(observer, "SELECT producer,event_id FROM unlocked_round") == ((DRAW,b"42"),)
            assert apply(writer, TASK_B, MALL, b"42", 6) == ("APPLIED", 6)
            assert apply(writer, TASK_B, MALL, b"42", 6) == ("REPLAY", 6)
            assert state(observer, TASK_B) == (6, ((MALL,b"42",6,6),), ())
            print("task A progress=11, unlocked=[1]; concurrent duplicate waited; task B independently receives 6")

            def fail():
                assert state(writer, TASK_C) == (21, ((MALL,b"43",21,21),), (1, 2))
                assert state(observer, TASK_C) == (0, (), ())
                raise InterruptedBeforeCommit

            try:
                with transaction(writer):
                    apply_locked(writer, TASK_C, MALL, b"43", 21, before_commit=fail)
            except InterruptedBeforeCommit:
                pass
            else:
                raise AssertionError("expected artificial transaction failure")
            assert state(observer, TASK_C) == (0, (), ())
            assert apply(writer, TASK_C, MALL, b"43", 21) == ("APPLIED", 21)
            assert apply(writer, TASK_C, MALL, b"43", 21) == ("REPLAY", 21)
            assert state(observer, TASK_C) == (21, ((MALL,b"43",21,21),), (1, 2))
            print("failure after all writes rolled back; retry unlocks rounds 1 and 2 once, with no reward paid")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
