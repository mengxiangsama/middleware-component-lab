#!/usr/bin/env python3
"""Verify whole-generation publication and pinned reads against isolated MySQL."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from queue import Queue
import runpy
import signal
import sys
import time

import pymysql


HERE = Path(__file__).resolve().parent
fixture = runpy.run_path(str(HERE.parent / "mysql-commission-settlement" / "verify.py"))
execute, tx = fixture["execute"], fixture["tx"]
connect = pymysql.connect
# In this lab the two required locations are fixed. In production resolve them
# from the authoritative warehouse list under the same versioning contract.
REQUIRED = {"east", "west"}


class NoActiveQuota(Exception):
    pass


class StaleQuota(Exception):
    pass


class AbortPublish(Exception):
    pass


def stage(conn, expected, entries):
    """Inside one write transaction: validate, lock, append, switch; caller commits."""
    keys = [warehouse for warehouse, _ in entries]
    if (len(keys) != len(REQUIRED) or set(keys) != REQUIRED
            or any(type(n) is not int or not 1 <= n <= 100 for _, n in entries)):
        raise ValueError("required warehouse missing, duplicated or invalid")
    ((active,),) = execute(conn, "SELECT revision FROM active_quota WHERE slot=1 FOR UPDATE")
    if active != expected:
        raise StaleQuota("reload active revision and re-review the changes")
    new = 1 if active is None else active + 1
    execute(conn, "INSERT INTO quota_revision VALUES (%s)", (new,))
    for warehouse, units in sorted(entries):
        execute(conn, "INSERT INTO warehouse_quota VALUES (%s,%s,%s)", (new, warehouse, units))
    execute(conn, "UPDATE active_quota SET revision=%s WHERE slot=1", (new,))
    return new


def active_revision(conn):
    ((revision,),) = execute(conn, "SELECT revision FROM active_quota WHERE slot=1")
    if revision is None:
        raise NoActiveQuota("pause dispatch: no published quota")
    return revision


def units_at(conn, revision, warehouse):
    rows = execute(conn, "SELECT max_units FROM warehouse_quota WHERE revision=%s AND warehouse=%s",
                   (revision, warehouse))
    if not rows:
        raise NoActiveQuota("pause dispatch: warehouse absent from pinned revision")
    return rows[0][0]


def expect_exception(error, function, *args):
    try:
        function(*args)
    except error:
        return
    raise AssertionError(f"expected {error.__name__}")


def exercise(config, _data):
    with ExitStack() as stack:
        admin = stack.enter_context(closing(connect(**config)))
        execute(admin, "CREATE DATABASE lab")
        cfg = dict(config, database="lab")
        writer, observer, request = [
            stack.enter_context(closing(connect(**cfg))) for _ in range(3)
        ]
        for statement in (HERE / "schema.sql").read_text().strip().rstrip(";").split(";"):
            execute(writer, statement)
        version, flavor = execute(observer, "SELECT VERSION(), @@version_comment")[0]
        assert version == "8.0.46" and "MySQL" in flavor
        execute(request, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        expect_exception(NoActiveQuota, active_revision, observer)
        initial = [("east", 12), ("west", 30)]
        proposed = [("east", 18), ("west", 24)]

        def publish(conn, expected, entries):
            with tx(conn):
                return stage(conn, expected, entries)

        def revisions():
            return execute(observer, "SELECT revision FROM quota_revision ORDER BY revision")

        def quantities(revision):
            return execute(observer, """
                SELECT warehouse,max_units FROM warehouse_quota WHERE revision=%s ORDER BY warehouse
            """, (revision,))

        assert publish(writer, None, initial) == 1
        for bad in ([("east", 18)], [("east", 18), ("east", 24)],
                    [("east", 18), ("west", 101)], [("east", True), ("west", 24)]):
            expect_exception(ValueError, publish, writer, 1, bad)
            assert active_revision(observer) == 1 and revisions() == ((1,),)
        expect_exception(NoActiveQuota, units_at, observer, 1, "north")
        try:
            with tx(writer):
                assert stage(writer, 1, proposed) == 2
                assert active_revision(writer) == 2
                assert active_revision(observer) == 1 and quantities(2) == ()
                raise AbortPublish
        except AbortPublish:
            pass
        assert active_revision(observer) == 1 and quantities(1) == tuple(initial)
        assert revisions() == ((1,),) and quantities(2) == ()

        started = Queue()

        def other_admin():
            with closing(connect(**cfg)) as contender:
                execute(contender, "SET SESSION innodb_lock_wait_timeout=8")
                started.put(execute(contender, "SELECT CONNECTION_ID()")[0][0])
                expect_exception(StaleQuota, publish, contender, 1, [("east", 40), ("west", 40)])

        writer_id = execute(writer, "SELECT CONNECTION_ID()")[0][0]
        with tx(request), ThreadPoolExecutor(max_workers=1) as workers:
            pinned = active_revision(request)
            assert pinned == 1 and units_at(request, pinned, "east") == 12
            with tx(writer):
                assert stage(writer, 1, proposed) == 2
                future = workers.submit(other_admin)
                other_id = started.get(timeout=3)
                until = time.monotonic() + 4
                while not execute(admin, """
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                """, (other_id, writer_id)):
                    if future.done() or time.monotonic() > until:
                        raise AssertionError("expected writer contention on pointer")
                    time.sleep(0.03)
                assert active_revision(observer) == 1 and quantities(2) == ()
            future.result(timeout=5)
            # RC rereads the pointer at the second step: mixing is demonstrably possible.
            assert (12, units_at(request, active_revision(request), "west")) == (12, 24)
            # The same request using the retained immutable generation reads a coherent pair.
            assert (12, units_at(request, pinned, "west")) == (12, 30)

        new = active_revision(observer)
        assert new == 2 and quantities(new) == tuple(proposed)
        assert revisions() == ((1,), (2,)) and quantities(1) == tuple(initial)
        print(f"MySQL {version}; cold startup blocked; four invalid batches and one rollback keep v1=12/30")
        print("observed concurrent publisher lock; stale publisher rejected; no v3 created")
        print("RC rereading pointer mixed 12/24; pinned request v1=12/30; new request v2=18/24")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    fixture["main"](*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
