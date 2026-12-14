"""PostgreSQL-only shipment leases. Run verify.py against a private cluster."""
from concurrent.futures import ThreadPoolExecutor
import time

from psycopg.errors import LockNotAvailable
from psycopg.pq import TransactionStatus


CLAIM_CURRENT = """
WITH candidate AS (
    SELECT id FROM job
    WHERE status='READY'
       OR (status='RUNNING' AND lease_until <= statement_timestamp())
    ORDER BY priority DESC, id
    LIMIT 1 FOR UPDATE SKIP LOCKED
)
UPDATE job j SET status='RUNNING', epoch=j.epoch+1,
                 lease_until=clock_timestamp() + INTERVAL '1 minute'
FROM candidate c WHERE j.id=c.id
RETURNING j.id,j.epoch
"""
FINISH_CURRENT = """
UPDATE job SET status='DONE', lease_until=NULL
WHERE id=%s AND epoch=%s AND status='RUNNING' AND lease_until > clock_timestamp()
RETURNING id,epoch
"""


def finish_in_transaction(conn, ticket):
    """Stage DONE under the caller's lock. The caller must commit any receipt with it."""
    if conn.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("an active transaction is required across both statements")
    row = conn.execute("""
        SELECT id FROM job WHERE id=%s AND epoch=%s AND status='RUNNING'
        FOR UPDATE
    """, ticket).fetchone()
    if row is None:
        return None
    # A separate statement, still holding this row. now() would be transaction time.
    return conn.execute(FINISH_CURRENT, ticket).fetchone()


def complete(conn, ticket):
    """Own the short transaction so no successful result escapes before commit."""
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("completion needs an idle connection")
    with conn.transaction():
        return finish_in_transaction(conn, ticket)


def wait_across_expiry(panel, blocker, worker, ticket, operation):
    task, epoch = ticket
    worker_pid = worker.info.backend_pid
    blocker_pid = blocker.info.backend_pid
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            locked = blocker.execute("SELECT epoch FROM job WHERE id=%s FOR UPDATE", (task,))
            assert locked.fetchone() == (epoch,)
            pending = pool.submit(operation)
            deadline = time.monotonic() + 4
            observed = False
            while time.monotonic() < deadline:
                blocked, valid = panel.execute("""
                    SELECT %s = ANY(pg_blocking_pids(%s)), clock_timestamp() < lease_until
                    FROM job WHERE id=%s
                """, (blocker_pid, worker_pid, task)).fetchone()
                if not valid:
                    assert observed and blocked, "did not observe lock wait across expiry"
                    break
                observed |= blocked
                time.sleep(.02)
            else:
                raise AssertionError("database clock did not cross lease deadline")
        finally:
            blocker.rollback()  # Release an unchanged row before waiting for the thread.
        return pending.result(timeout=7)


def verify_waits(panel, blocker, worker, next_worker, fixed_sql):
    assert panel.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
    assert worker.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
    worker.execute("SET statement_timeout = '6s'")
    worker.commit()
    for task, mode in [("000031", "prefetched"), ("000032", "inline"), ("000033", "locked")]:
        ticket = (task, 1)
        panel.execute("""
            INSERT INTO job(id,priority,status,epoch,lease_until)
            VALUES (%s,10,'RUNNING',1,clock_timestamp()+INTERVAL '1.2 seconds')
        """, (task,))

        def try_write():
            if mode == "locked":
                return complete(worker, ticket)
            # Negative controls only. Neither illegal result may be committed.
            try:
                if mode == "prefetched":
                    stamp, = worker.execute("SELECT clock_timestamp()").fetchone()
                    return worker.execute(fixed_sql, (*ticket, stamp)).fetchone()
                return worker.execute(FINISH_CURRENT, ticket).fetchone()
            finally:
                worker.rollback()

        result = wait_across_expiry(panel, blocker, worker, ticket, try_write)
        assert result == (None if mode == "locked" else ticket)
        row = panel.execute("""
            SELECT status, epoch, lease_until <= clock_timestamp() FROM job WHERE id=%s
        """, (task,)).fetchone()
        assert row == ("RUNNING", 1, True)
        with next_worker.transaction():
            fresh = next_worker.execute(CLAIM_CURRENT).fetchone()
            assert fresh == (task, 2)
        stale = complete(worker, ticket)
        accepted = complete(next_worker, fresh)
        replay = complete(next_worker, fresh)
        assert (stale, accepted, replay) == (None, fresh, None)
        state = panel.execute("SELECT status,epoch,lease_until FROM job WHERE id=%s", (task,))
        assert state.fetchone() == ("DONE", 2, None)
        print(f"PASS {mode} blocked across expiry; matched={int(result is not None)}; "
              f"{'rejected' if mode == 'locked' else 'rolled back'}; takeover={task}/2 DONE")
    print("PASS stale=0 current=1 duplicate=0 for all three tasks")

    # A lock timeout is not a rejected ticket. Retry only after the transaction aborts.
    panel.execute("INSERT INTO job(id,priority) VALUES ('000034',10)")
    with next_worker.transaction():
        live = next_worker.execute(CLAIM_CURRENT).fetchone()
        assert live == ("000034", 1)
    worker.execute("SET lock_timeout = '150ms'")
    worker.commit()
    try:
        blocker.execute("SELECT id FROM job WHERE id=%s FOR UPDATE", (live[0],)).fetchone()
        try:
            complete(worker, live)
        except LockNotAvailable as exc:
            assert exc.sqlstate == "55P03"
            assert worker.info.transaction_status == TransactionStatus.IDLE
        else:
            raise AssertionError("expected lock timeout")
        state = panel.execute("SELECT status,epoch FROM job WHERE id=%s", (live[0],))
        assert state.fetchone() == ("RUNNING", 1)
    finally:
        blocker.rollback()
    retry = complete(worker, live)
    replay = complete(worker, live)
    assert (retry, replay) == (live, None)
    state = panel.execute("SELECT status,epoch,lease_until FROM job WHERE id=%s", (live[0],))
    assert state.fetchone() == ("DONE", 1, None)
    print("PASS lock timeout=55P03; rolled back to IDLE; retry=000034/1 DONE; replay=0")

    # Do not commit or roll back a caller's open transaction.
    worker.execute("INSERT INTO job(id,priority) VALUES ('CALLER',10)")
    try:
        complete(worker, fresh)
    except ValueError:
        assert worker.execute("SELECT id FROM job WHERE id='CALLER'").fetchone() == ("CALLER",)
        assert panel.execute("SELECT id FROM job WHERE id='CALLER'").fetchone() is None
    else:
        raise AssertionError("accepted a connection with an active transaction")
    finally:
        worker.rollback()
    assert panel.execute("SELECT id FROM job WHERE id='CALLER'").fetchone() is None
    print("PASS active caller transaction refused and untouched")
