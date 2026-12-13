"""Keep warehouse quota revisions while cross-connection requests still use them."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time
from uuid import uuid4

from verify import NoActiveQuota, connect, execute as sql, expect_exception, fixture, stage, tx

HERE = Path(__file__).resolve().parent


def lock_active(db):
    return sql(db, "SELECT revision FROM active_quota WHERE slot=1 FOR UPDATE")[0][0]


def pin(db, attempt):
    with tx(db):
        active = lock_active(db)
        rows = sql(db, "SELECT revision FROM quota_request_pin WHERE pin_id=%s FOR UPDATE", (attempt,))
        if rows:
            if rows[0][0] is None:
                raise NoActiveQuota("closed request attempt cannot reopen")
            return rows[0][0]
        if active is None:
            raise NoActiveQuota("pause: no revision")
        sql(db, "INSERT INTO quota_request_pin VALUES (%s,%s)", (attempt, active))
        return active


def pinned_pair(db, attempt):
    rows = sql(db, """
        SELECT q.revision,q.warehouse,q.max_units FROM quota_request_pin p
        JOIN warehouse_quota q ON q.revision=p.revision
        WHERE p.pin_id=%s ORDER BY q.warehouse
    """, (attempt,))
    if tuple(row[1] for row in rows) != ("east","west"):
        raise NoActiveQuota("pause: request pin missing/closed or generation incomplete")
    return rows[0][0], tuple(row[2] for row in rows)


def close_locked(db, attempt):
    # Only call once all request work using this pin has stopped.
    lock_active(db)
    sql(db, "UPDATE quota_request_pin SET revision=NULL WHERE pin_id=%s AND revision IS NOT NULL", (attempt,))


def collect(db, old):
    # One administrative candidate per transaction. Retention/time criteria
    # are chosen outside this lab; they do not override these database gates.
    with tx(db):
        active = lock_active(db)
        if active is None or old >= active:
            return "KEEP_ACTIVE_OR_FUTURE"
        if sql(db, "SELECT pin_id FROM quota_request_pin WHERE revision=%s LIMIT 1 FOR SHARE", (old,)):
            return "KEEP_PINNED"
        if not sql(db, "SELECT revision FROM quota_revision WHERE revision=%s FOR UPDATE", (old,)):
            return "ABSENT"
        sql(db, "DELETE FROM warehouse_quota WHERE revision=%s", (old,))
        sql(db, "DELETE FROM quota_revision WHERE revision=%s", (old,))
        return "RETIRED"


def exercise(config, _data):
    with closing(connect(**config)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE quota_retention_lab")
    cfg = dict(config, database="quota_retention_lab")
    job, second, fresh = (uuid4().bytes for _ in range(3))
    with closing(connect(**cfg)) as write, closing(connect(**cfg)) as client, closing(connect(**cfg)) as obs:
        for name in ("schema.sql", "retention.sql"):
            for stmt in filter(str.strip, (HERE/name).read_text().split(";")):
                sql(write, stmt)
        expect_exception(NoActiveQuota, pin, client, job)
        with tx(write):
            assert stage(write, None, [("east",12),("west",30)]) == 1
        assert pin(client, job) == 1 and pin(client, second) == 1
        assert pinned_pair(obs, job) == (1,(12,30))
        with tx(write):
            assert stage(write, 1, [("east",18),("west",24)]) == 2
        assert pin(client, fresh) == 2
        assert pin(client, job) == 1  # an active attempt is never moved to v2
        assert collect(write,2) == "KEEP_ACTIVE_OR_FUTURE"
        assert collect(write,3) == "KEEP_ACTIVE_OR_FUTURE"
        assert collect(write,1) == "KEEP_PINNED"
        assert pinned_pair(obs,job) == (1,(12,30))
        assert pinned_pair(obs,fresh) == (2,(18,24))
        with tx(write):
            close_locked(write,second)
        assert collect(write,1) == "KEEP_PINNED"
        expect_exception(NoActiveQuota, pinned_pair, obs, second)

        # Roll back a close first: the still-usable request must not lose v1.
        try:
            with tx(write):
                close_locked(write,job)
                assert pinned_pair(obs,job) == (1,(12,30))
                raise RuntimeError("simulated aborted close")
        except RuntimeError as error:
            assert str(error) == "simulated aborted close"
        assert collect(write,1) == "KEEP_PINNED"

        started = Queue()
        holder = sql(write, "SELECT CONNECTION_ID()")[0][0]
        def reclaim_old():
            with closing(connect(**cfg)) as contender:
                sql(contender,"SET SESSION innodb_lock_wait_timeout=8")
                started.put(sql(contender,"SELECT CONNECTION_ID()")[0][0])
                return collect(contender,1)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with tx(write):
                close_locked(write,job)
                waiter = pool.submit(reclaim_old)
                contender = started.get(timeout=3)
                deadline = time.monotonic()+4
                while not sql(obs,"""
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    WHERE l.OBJECT_SCHEMA='quota_retention_lab' AND l.OBJECT_NAME='active_quota'
                    AND r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                """,(contender,holder)):
                    if waiter.done() or time.monotonic()>=deadline:
                        raise AssertionError("expected actual wait on active_quota")
                    time.sleep(.02)
                assert pinned_pair(obs,job) == (1,(12,30))
            assert waiter.result(timeout=5) == "RETIRED"

        assert sql(obs,"SELECT revision FROM quota_revision ORDER BY revision") == ((2,),)
        assert sql(obs,"SELECT revision,warehouse,max_units FROM warehouse_quota ORDER BY warehouse") == (
            (2,"east",18),(2,"west",24))
        assert collect(write,1) == "ABSENT"
        expect_exception(NoActiveQuota, pinned_pair, obs, job)
        expect_exception(NoActiveQuota, pin, client, job)
        expect_exception(NoActiveQuota, pinned_pair, obs, uuid4().bytes)
        assert pinned_pair(obs,fresh) == (2,(18,24))
        print("while pinned: old request remains v1=12/30 across connections, fresh request v2=18/24")
        print("current/future preserved, failed close leaves old pin; real GC lock wait before final close commits")
        print("post-close: old details removed, replayed/stale token denied, current v2 unchanged")


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, fixture["interrupt"])
    fixture["main"](*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
