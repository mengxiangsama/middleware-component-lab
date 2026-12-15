"""Real process exits around a shipment COMMIT. Neither database server is killed."""
from multiprocessing import get_context
import os
import select
import signal
import time

import psycopg
from psycopg.pq import TransactionStatus

from run_lab import GROUP, STREAM, claim_current, durable_receipt, write_current


def recover(writer, reader, stream, delivery, expected_units):
    """Reconcile a previously claimed delivery. Both connections must be idle and independent."""
    if writer is reader or not all(
            c.autocommit and c.info.transaction_status == TransactionStatus.IDLE
            for c in (writer, reader)):
        raise ValueError("need two idle autocommit connections")
    if type(expected_units) is not int or not 1 <= expected_units <= 2**31 - 1:
        raise ValueError("invalid expected units")
    task = delivery[3]
    written = False
    if durable_receipt(reader, task) is None:
        ticket = claim_current(writer, task)
        if ticket is not None:
            with writer.transaction():
                written = write_current(writer, ticket, expected_units)
    # A concurrent commit may have won since our first read. Never ACK on a local return value.
    result = durable_receipt(reader, task)
    if result is None:
        return "pending", 0
    if result[1] != expected_units:
        return "conflict", 0
    return ("written" if written else "reused"), stream.guarded_ack(delivery)


def worker(opts, stream, stage, gate):
    """A fresh process opens its own connections and blocks at exactly one selected boundary."""
    with gate, psycopg.connect(**opts, autocommit=True) as db:
        delivery = stream.read(f"writer-{os.getpid()}")
        task = delivery[3]
        ticket = claim_current(db, task, seconds=3 if stage == "before" else 30)
        assert ticket == (task, 1)
        backend = db.info.backend_pid
        db.execute("BEGIN")
        assert write_current(db, ticket, 12)
        assert durable_receipt(db, task) == (1, 12)
        if stage == "unread":
            # Only this fault injection uses libpq directly. Flush the entire COMMIT,
            # then never consume input or call get_result() in the worker.
            pg = db.pgconn
            pg.send_query(b"COMMIT")
            while True:
                remaining = pg.flush()
                if remaining == 0:
                    break
                if remaining != 1:
                    raise RuntimeError("COMMIT flush failed")
                if not select.select([], [pg.socket], [], 2)[1]:
                    raise TimeoutError("COMMIT not flushed")
            assert pg.transaction_status == TransactionStatus.ACTIVE
        elif stage == "before":
            assert db.info.transaction_status == TransactionStatus.INTRANS
        else:
            assert stage in ("returned", "control")
            db.execute("COMMIT")
            assert db.info.transaction_status == TransactionStatus.IDLE
        gate.send((stage, os.getpid(), backend, delivery))
        if not gate.poll(15) or gate.recv() != "continue" or stage != "control":
            raise RuntimeError("unexpected release")
        with psycopg.connect(**opts, autocommit=True) as reader:
            gate.send(stream.ack_after_db(reader, delivery))


def wait_for(condition, message, timeout=6):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return
        time.sleep(.02)
    raise TimeoutError(message)


def job_state(panel, task):
    return panel.execute("""
        SELECT j.status,j.epoch,r.epoch,r.units,j.xmin::text,r.xmin::text
        FROM job j LEFT JOIN shipment_receipt r ON r.task_id=j.id
        WHERE j.id=%s
    """, (task,)).fetchone()


def interrupt(opts, panel, stream, task, stage):
    panel.execute("INSERT INTO job(id,priority) VALUES (%s,5)", (task,))
    event = stream("XADD", STREAM, "*", "job", task)
    ctx = get_context("spawn")
    gate, child = ctx.Pipe()
    proc = ctx.Process(target=worker, args=(opts, stream, stage, child))
    proc.start()
    child.close()
    try:
        assert gate.poll(12), "worker missed boundary"
        mark, pid, backend, old = gate.recv()
        assert (mark, pid) == (stage, proc.pid) and proc.is_alive()
        assert old == stream.token(event, f"writer-{pid}", 1, task)

        def activity():
            return panel.execute("""
                SELECT state, xact_start IS NOT NULL, query='COMMIT'
                FROM pg_stat_activity WHERE pid=%s AND datname=current_database()
            """, (backend,)).fetchone()

        if stage == "before":
            wait_for(lambda: activity() == ("idle in transaction", True, False), "no open writer")
            assert job_state(panel, task)[:4] == ("RUNNING", 1, None, None)
            assert stream.ack_after_db(panel, old) == 0
        else:
            wait_for(lambda: activity() == ("idle", False, True), "no observed COMMIT")
            assert job_state(panel, task)[:4] == ("DONE", 1, 1, 12)
        observed = job_state(panel, task)
        assert stream.token(event, old[1], 1, task) == old
        if stage == "control":
            gate.send("continue")
            assert gate.poll(6) and gate.recv() == 1
        else:
            assert proc.is_alive()
            proc.kill()
        proc.join(6)
        assert proc.exitcode == (0 if stage == "control" else -signal.SIGKILL)
        print(f"owned worker pid={pid} stage={stage} exit={proc.exitcode}")
        wait_for(lambda: activity() is None, "old client session still connected")
        assert job_state(panel, task) == observed
        return old, observed
    finally:
        gate.close()
        if proc.is_alive():
            proc.kill()
            proc.join(5)
        proc.close()


def verify_kills(opts, panel, stream):
    with psycopg.connect(**opts, autocommit=True) as writer:
        old, state = interrupt(opts, panel, stream, "SHIP-44", "control")
        assert stream.pending(old[0]) == [] and state[:4] == ("DONE", 1, 1, 12)
        print("PASS control: worker returned COMMIT, ACK=1, exit=0, pending=0")

        for task, stage in (("SHIP-45", "before"), ("SHIP-46", "unread"), ("SHIP-47", "returned")):
            old, state = interrupt(opts, panel, stream, task, stage)
            assert stream.token(old[0], old[1], 1, task) == old
            active = stream.reclaim(old, "rescue", task, 2)
            assert stream.guarded_ack(old) == 0
            assert stream.token(old[0], "rescue", 2, task) == active

            def expired():
                return panel.execute("""
                    SELECT lease_until <= clock_timestamp() FROM job WHERE id=%s
                """, (task,)).fetchone() == (True,)

            if stage == "before":
                assert not expired()
                assert recover(writer, panel, stream, active, 12) == ("pending", 0)
                assert job_state(panel, task) == state
                assert stream.token(old[0], "rescue", 2, task) == active
                wait_for(expired, "business lease did not expire")
                assert recover(writer, panel, stream, active, 12) == ("written", 1)
                assert job_state(panel, task)[:4] == ("DONE", 2, 2, 12)
                print("PASS before COMMIT: killed, RUNNING/1, receipt absent, early ACK=0; expired -> DONE/2, ACK=1")
            else:
                assert recover(writer, panel, stream, active, 99) == ("conflict", 0)
                assert stream.token(old[0], "rescue", 2, task) == active
                assert recover(writer, panel, stream, active, 12) == ("reused", 1)
                assert job_state(panel, task) == state
                print(f"PASS {stage} COMMIT: killed, DONE/1 visible, wrong units ACK=0, reused both rows, ACK=1")

            assert stream.pending(old[0]) == []
            assert recover(writer, panel, stream, active, 12) == ("reused", 0)
            final = job_state(panel, task)
            duplicate = stream.fresh("duplicate", task)
            assert duplicate[0] != old[0]
            assert recover(writer, panel, stream, duplicate, 12) == ("reused", 1)
            assert job_state(panel, task) == final and stream.pending(duplicate[0]) == []

    assert panel.execute("""
        SELECT task_id,epoch,units FROM shipment_receipt
        WHERE task_id IN ('SHIP-44','SHIP-45','SHIP-46','SHIP-47') ORDER BY task_id
    """).fetchall() == [("SHIP-44", 1, 12), ("SHIP-45", 2, 12),
                        ("SHIP-46", 1, 12), ("SHIP-47", 1, 12)]
    assert panel.execute("SELECT status,epoch FROM job WHERE id='UNRELATED'").fetchone() == ("READY", 0)
    assert stream("XPENDING", STREAM, GROUP)[0] == 0
    print("PASS recovery: stale and repeated ACK=0, 3 duplicate events reused, 4 receipts/48 units, pending=0")
