"""Kill only disposable worker processes around a local MySQL completion commit."""
from contextlib import closing, contextmanager
import multiprocessing as mp
from pathlib import Path
import signal
import sys
import time
from uuid import uuid4

from verify import NoActiveQuota, connect, execute as sql, expect_exception, fixture, stage, tx
from verify_retention import collect, lock_active, pin, pinned_pair

HERE = Path(__file__).resolve().parent
ATTEMPT = "SELECT revision,state FROM dispatch_attempt WHERE attempt_id=%s FOR UPDATE"
RESULT = "SELECT revision,east_limit,west_limit FROM dispatch_result WHERE attempt_id=%s"


def register(conn, key):
    """Bind the original attempt and its quota reference in one transaction."""
    with tx(conn):
        v = lock_active(conn)
        assert v is not None
        sql(conn, "INSERT INTO quota_request_pin VALUES (%s,%s)", (key, v))
        sql(conn, "INSERT INTO dispatch_attempt VALUES (%s,%s,'ACTIVE')", (key, v))
        return v


def finish(conn, key, before_commit=None):
    """A local side effect only: persist the chosen limits and terminal marker together."""
    with tx(conn):
        ((version, state),) = sql(conn, ATTEMPT, (key,))
        if state == "COMPLETE":
            ((result_version, east, west),) = sql(conn, RESULT, (key,))
            assert result_version == version
            return "REPLAY", (result_version, east, west)

        # All writers hold the attempt row. A finishing transaction never acquires
        # the active root: it must not invert the reconciliation lock order.
        pinned, (east, west) = pinned_pair(conn, key)
        assert (pinned, state) == (version, "ACTIVE")
        sql(conn, "INSERT INTO dispatch_result VALUES (%s,%s,%s,%s)", (key, version, east, west))
        sql(conn, "UPDATE dispatch_attempt SET state='COMPLETE' WHERE attempt_id=%s", (key,))
        if before_commit:
            before_commit()
        return "COMMITTED", (version, east, west)


def reconcile(conn, key):
    # Follow the same root-first order as registration and GC. Keep audit records.
    with tx(conn):
        lock_active(conn)
        rows = sql(conn, ATTEMPT, (key,))
        pins = sql(conn, "SELECT revision FROM quota_request_pin WHERE pin_id=%s FOR UPDATE", (key,))
        if not rows or not pins:
            return "NEEDS_REVIEW"
        ((version, state),) = rows
        if state != "COMPLETE":
            return "KEEP_ACTIVE"
        proof = sql(conn, RESULT, (key,))
        if len(proof) != 1 or proof[0][0] != version:
            return "NEEDS_REVIEW"
        pinned = pins[0][0]
        if pinned is None:
            return "ALREADY_RELEASED"
        if pinned != version:
            return "NEEDS_REVIEW"
        sql(conn, "UPDATE quota_request_pin SET revision=NULL WHERE pin_id=%s AND revision=%s", (key, version))
        return "RELEASED"


def subprocess_worker(cfg, key, phase, registered, proceed, reached):
    with closing(connect(**cfg)) as worker:
        register(worker, key)
        registered.set()
        if not proceed.wait(10):
            raise RuntimeError("fixture did not allow work")
        if phase == "before":
            def pause():
                reached.set()
                time.sleep(15)
            finish(worker, key, before_commit=pause)
        else:
            assert finish(worker, key)[0] == "COMMITTED"
            reached.set()
            time.sleep(15)


@contextmanager
def worker(ctx, cfg, key, phase):
    registered, proceed, reached = (ctx.Event() for _ in range(3))
    child = ctx.Process(target=subprocess_worker, args=(cfg, key, phase, registered, proceed, reached))
    child.start()
    try:
        assert registered.wait(5), "child did not commit the original quota pin"
        yield child, proceed, reached
    finally:
        if child.is_alive():
            child.kill()
        child.join(5)
        assert child.exitcode == -signal.SIGKILL, child.exitcode
        child.close()


def observe(conn, key):
    return (sql(conn, "SELECT revision,state FROM dispatch_attempt WHERE attempt_id=%s", (key,)),
            sql(conn, RESULT, (key,)))


def exercise(config, _data):
    with closing(connect(**config)) as admin:
        assert sql(admin, "SELECT VERSION(),@@default_storage_engine") == (("8.0.46","InnoDB"),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE quota_dispatch_recovery")
    cfg = dict(config, database="quota_dispatch_recovery")
    completed, interrupted, unknown, fresh = (uuid4().bytes for _ in range(4))
    ctx = mp.get_context("spawn")
    with closing(connect(**cfg)) as admin, closing(connect(**cfg)) as observer:
        for name in ("schema.sql", "retention.sql", "dispatch-recovery.sql"):
            for cmd in filter(str.strip, (HERE/name).read_text().split(";")):
                sql(admin, cmd)
        with tx(admin):
            assert stage(admin, None, [("east",12),("west",30)]) == 1

        with worker(ctx, cfg, completed, "after") as (_, go_committed, committed):
            with worker(ctx, cfg, interrupted, "before") as (_, go_uncommitted, uncommitted):
                assert pinned_pair(observer, completed) == pinned_pair(observer, interrupted) == (1,(12,30))
                with tx(admin):
                    assert stage(admin, 1, [("east",18),("west",24)]) == 2
                assert register(admin, fresh) == 2 and pinned_pair(observer, fresh) == (2,(18,24))
                go_uncommitted.set()
                assert uncommitted.wait(6)
                assert observe(observer, interrupted) == (((1,"ACTIVE"),), ())
            # The uncommitted worker really died; the DB connection rolled back.
            assert observe(observer, interrupted) == (((1,"ACTIVE"),), ())
            go_committed.set()
            assert committed.wait(6)
            assert observe(observer, completed) == (((1,"COMPLETE"),), ((1,12,30),))
        # Committed terminal evidence closes only the matching pin.
        assert reconcile(admin, completed) == "RELEASED"
        assert reconcile(admin, completed) == "ALREADY_RELEASED"
        assert reconcile(admin, interrupted) == "KEEP_ACTIVE"
        assert reconcile(admin, unknown) == "NEEDS_REVIEW"
        assert collect(admin, 1) == "KEEP_PINNED"
        assert pinned_pair(observer, interrupted) == (1,(12,30))
        print("SIGKILL after commit: terminal proof closed old pin; before commit: ACTIVE, no result, v1 protected")

        # Recovery resumes the same attempt and does not accidentally switch it to v2.
        with closing(connect(**cfg)) as replacement:
            assert finish(replacement, interrupted) == ("COMMITTED", (1,12,30))
            assert finish(replacement, interrupted) == ("REPLAY", (1,12,30))
        assert reconcile(admin, interrupted) == "RELEASED"
        assert collect(admin, 1) == "RETIRED"
        for old in (completed, interrupted):
            assert observe(observer, old) == (((1,"COMPLETE"),), ((1,12,30),))
            assert finish(admin, old) == ("REPLAY", (1,12,30))
            expect_exception(NoActiveQuota, pinned_pair, observer, old)
            expect_exception(NoActiveQuota, pin, observer, old)
        assert pinned_pair(observer, fresh) == (2,(18,24))
        assert sql(observer, "SELECT revision FROM quota_revision") == ((2,),)
        print("retry completes original v1=12/30 exactly once; v1 then collected; existing v2=18/24 unchanged")


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, fixture["interrupt"])
    fixture["main"](*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
