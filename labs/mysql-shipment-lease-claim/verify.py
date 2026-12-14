"""Test durable task leases with MySQL's wall clock; receipts are synthetic."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path
from queue import Queue
import runpy
import signal
import sys
import time

import pymysql


HERE = Path(__file__).resolve().parent
fixture = runpy.run_path(str(HERE.parent / "mysql-commission-settlement" / "verify.py"))
sql, tx = fixture["execute"], fixture["tx"]
LEASE_US = 4_000_000


@dataclass(frozen=True)
class Ticket:
    id: int
    worker: bytes
    epoch: int


class AbortTestWrite(Exception):
    pass


def choose(conn, worker, lease_us):
    """Change task ownership inside the same short transaction as the locking read."""
    if not isinstance(worker, bytes) or not 0 < len(worker) <= 48 or lease_us <= 0:
        raise ValueError("invalid lease")
    rows = sql(conn, """
        SELECT id,epoch FROM ship_task WHERE next_claim_at <= UTC_TIMESTAMP(6)
        ORDER BY next_claim_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
    """)
    if not rows:
        return None
    id_, epoch = rows[0]
    sql(conn, """
        UPDATE ship_task SET routing_state='RUNNING',worker=%s,epoch=epoch+1,
            next_claim_at=TIMESTAMPADD(MICROSECOND,%s,UTC_TIMESTAMP(6))
        WHERE id=%s
    """, (worker, lease_us, id_))
    return Ticket(id_, worker, epoch + 1)


def claim(conn, worker, lease_us=LEASE_US):
    with tx(conn):
        return choose(conn, worker, lease_us)


# This statement is safe only after the same transaction already holds the row lock.
COMPLETE = """
    UPDATE ship_task SET routing_state='DONE',next_claim_at=NULL
    WHERE id=%s AND worker=%s AND epoch=%s AND routing_state='RUNNING'
          AND next_claim_at > UTC_TIMESTAMP(6)
"""


def mark_done(conn, ticket):
    with conn.cursor() as cursor:
        return cursor.execute(COMPLETE, (ticket.id, ticket.worker, ticket.epoch))


def finish(conn, ticket, receipt, *, abort_for_test=False):
    if not isinstance(receipt, bytes) or not 0 < len(receipt) <= 80:
        raise ValueError("invalid receipt")
    with tx(conn):
        rows = sql(conn, """
            SELECT routing_state,worker,epoch FROM ship_task WHERE id=%s FOR UPDATE
        """, (ticket.id,))
        if not rows:
            return "STALE"
        status, owner, epoch = rows[0]
        if (owner, epoch) != (ticket.worker, ticket.epoch):
            return "STALE"
        if status == "DONE":
            stored = sql(conn, "SELECT epoch,receipt FROM ship_receipt WHERE task_id=%s FOR UPDATE",
                         (ticket.id,))
            return "REPLAY" if stored == ((ticket.epoch, receipt),) else "CONFLICT"
        # New statement obtains database time *after* the locking read has returned.
        if mark_done(conn, ticket) != 1:
            return "EXPIRED"
        sql(conn, "INSERT INTO ship_receipt VALUES (%s,%s,%s)", (ticket.id, ticket.epoch, receipt))
        if abort_for_test:
            raise AbortTestWrite
        return "COMMITTED"


def renew(conn, ticket, lease_us):
    """Extend from the database's lock-acquired time; never revive or shorten."""
    if not isinstance(lease_us, int) or not 0 < lease_us <= 30_000_000:
        raise ValueError("invalid renewal duration")
    with tx(conn):
        rows = sql(conn, """
            SELECT routing_state,worker,epoch,next_claim_at
            FROM ship_task WHERE id=%s FOR UPDATE
        """, (ticket.id,))
        if not rows or rows[0][:3] != ("RUNNING", ticket.worker, ticket.epoch):
            return "STALE", None
        deadline = rows[0][3]
        now, candidate = sql(conn, """
            SELECT UTC_TIMESTAMP(6), TIMESTAMPADD(MICROSECOND,%s,UTC_TIMESTAMP(6))
        """, (lease_us,))[0]
        if now >= deadline:
            return "EXPIRED", deadline
        if candidate <= deadline:
            return "UNCHANGED", deadline
        sql(conn, "UPDATE ship_task SET next_claim_at=%s WHERE id=%s",
            (candidate, ticket.id))
        return "RENEWED", candidate


def db_connection(cfg):
    conn = pymysql.connect(**cfg)
    try:
        sql(conn, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        sql(conn, "SET SESSION innodb_lock_wait_timeout=9")
        return conn
    except BaseException:
        conn.close()
        raise


def wait_over_deadline(observer, blocker, cfg, ticket, action):
    """Start a statement while the lease is valid, then release its blocker after real expiry."""
    entered = Queue()

    def blocked_action():
        with closing(db_connection(cfg)) as candidate:
            entered.put(sql(candidate, "SELECT CONNECTION_ID()")[0][0])
            return action(candidate)

    fresh = "SELECT next_claim_at > UTC_TIMESTAMP(6) FROM ship_task WHERE id=%s"
    owner_id = sql(blocker, "SELECT CONNECTION_ID()")[0][0]
    with ThreadPoolExecutor(max_workers=1) as pool:
        with tx(blocker):
            sql(blocker, "SELECT id FROM ship_task WHERE id=%s FOR UPDATE", (ticket.id,))
            assert sql(observer, fresh, (ticket.id,)) == ((1,),)
            result = pool.submit(blocked_action)
            waiting_id = entered.get(timeout=2)
            observed_until = time.monotonic() + 2
            while not sql(observer, """
                SELECT 1 FROM performance_schema.data_lock_waits w
                JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
            """, (waiting_id, owner_id)):
                if result.done() or time.monotonic() > observed_until:
                    raise AssertionError("no expected InnoDB row wait")
                time.sleep(0.03)
            assert sql(observer, fresh, (ticket.id,)) == ((1,),), "wait did not begin before expiry"
            until = time.monotonic() + 6
            while sql(observer, fresh, (ticket.id,)) == ((1,),):
                if result.done() or time.monotonic() > until:
                    raise AssertionError("lease did not expire while lock was held")
                time.sleep(0.035)
            assert not result.done()
        return result.result(timeout=4)


def exercise(config, _data):
    with ExitStack() as stack:
        admin = stack.enter_context(closing(pymysql.connect(**config)))
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        sql(admin, "CREATE DATABASE lab")
        cfg = dict(config, database="lab")
        observer, a, b = [stack.enter_context(closing(db_connection(cfg))) for _ in range(3)]
        for statement in (HERE / "schema.sql").read_text().strip().rstrip(";").split(";"):
            sql(a, statement)
        sql(a, "INSERT INTO ship_task(id,routing_state,next_claim_at) VALUES "
               "(101,'READY',UTC_TIMESTAMP(6)),(102,'READY',UTC_TIMESTAMP(6))")
        # A deliberately does not commit the reservation for 101.
        a.begin()
        try:
            assert choose(a, b"A-uncommitted", LEASE_US) == Ticket(101, b"A-uncommitted", 1)
            second = claim(b, b"B", 10_000_000)
            assert second == Ticket(102, b"B", 1), "SKIP LOCKED did not serve another row"
            assert finish(b, second, b"R-102") == "COMMITTED"
            assert sql(observer, "SELECT routing_state FROM ship_task WHERE id=101") == (("READY",),)
        finally:
            a.rollback()

        old = claim(a, b"A")
        assert old == Ticket(101, b"A", 1)
        assert claim(b, b"B") is None, "lease was taken before expiration"
        denied = wait_over_deadline(observer, b, cfg, old,
                                    lambda candidate: finish(candidate, old, b"old-101"))
        assert denied == "EXPIRED"
        assert sql(observer, "SELECT COUNT(*) FROM ship_receipt WHERE task_id=101") == ((0,),)
        print("101: old completion waited before expiry; lock released after expiry; receipt rejected")

        current = claim(b, b"B", 15_000_000)
        assert current == Ticket(101, b"B", 2)
        assert finish(a, old, b"old-101") == "STALE"
        try:
            finish(b, current, b"new-101", abort_for_test=True)
        except AbortTestWrite:
            pass
        else:
            raise AssertionError("missing rollback injection")
        assert sql(observer, "SELECT routing_state,worker,epoch FROM ship_task WHERE id=101") == (("RUNNING", b"B", 2),)
        assert sql(observer, "SELECT COUNT(*) FROM ship_receipt WHERE task_id=101") == ((0,),)
        assert finish(b, current, b"new-101") == "COMMITTED"
        assert finish(a, current, b"new-101") == "REPLAY"  # same logical ticket on another connection
        assert finish(a, current, b"different-101") == "CONFLICT"
        assert finish(a, old, b"new-101") == "STALE"
        assert sql(observer, "SELECT epoch,receipt FROM ship_receipt WHERE task_id=101") == ((2, b"new-101"),)
        assert claim(a, b"A") is None
        print("101: reclaim epoch 1 -> 2; rolled-back result absent; new receipt once; replay/conflict separated")

        sql(a, "INSERT INTO ship_task(id,routing_state,next_claim_at) VALUES (201,'READY',UTC_TIMESTAMP(6))")
        unsafe_ticket = claim(a, b"unsafe-control")
        assert unsafe_ticket == Ticket(201, b"unsafe-control", 1)

        def unsafe(candidate):
            candidate.begin()
            try:
                return mark_done(candidate, unsafe_ticket)
            finally:
                candidate.rollback()  # keep the negative control out of the business result

        assert wait_over_deadline(observer, b, cfg, unsafe_ticket, unsafe) == 1,             "negative control did not expose statement-start timestamp"
        assert sql(observer, "SELECT routing_state,epoch FROM ship_task WHERE id=201") == (("RUNNING", 1),)
        assert sql(observer, "SELECT task_id,epoch,receipt FROM ship_receipt ORDER BY task_id") == (
            (101, 2, b"new-101"), (102, 1, b"R-102"),
        )
        print("201 negative control: one UPDATE started before expiry matched after waiting; rolled back")
        print("MySQL 8.0.46 InnoDB READ COMMITTED; task 102 skipped locked task 101")


def exercise_renew(config, _data):
    with ExitStack() as stack:
        admin = stack.enter_context(closing(pymysql.connect(**config)))
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE lab")
        cfg = dict(config, database="lab")
        observer, a, b = [stack.enter_context(closing(db_connection(cfg))) for _ in range(3)]
        for statement in (HERE / "schema.sql").read_text().strip().rstrip(";").split(";"):
            sql(a, statement)

        def add(task):
            sql(a, "INSERT INTO ship_task(id,routing_state,next_claim_at) "
                   "VALUES (%s,'READY',UTC_TIMESTAMP(6))", (task,))

        def state(task):
            return sql(observer, "SELECT routing_state,worker,epoch,next_claim_at "
                                 "FROM ship_task WHERE id=%s", (task,))[0]

        add(301)
        held = claim(a, b"A", 2_000_000)
        assert held == Ticket(301, b"A", 1)
        first = state(301)[3]
        result, extended = renew(a, held, 8_000_000)
        assert result == "RENEWED" and extended > first
        assert renew(a, held, 500_000) == ("UNCHANGED", extended)
        assert state(301) == ("RUNNING", b"A", 1, extended)
        until = time.monotonic() + 4
        while sql(observer, "SELECT UTC_TIMESTAMP(6) < %s", (first,)) == ((1,),):
            assert time.monotonic() < until
            time.sleep(.04)
        assert claim(b, b"B") is None, "B reclaimed at the old deadline"
        assert finish(a, held, b"renewed") == "COMMITTED"
        assert renew(a, held, 8_000_000) == ("STALE", None)
        print("301: renewed without changing epoch; shorter request unchanged; old deadline still protected")

        add(302)
        old = claim(a, b"A")
        assert old == Ticket(302, b"A", 1)
        old_deadline = state(302)[3]
        waited = wait_over_deadline(observer, b, cfg, old, lambda c: renew(c, old, 8_000_000))
        assert waited == ("EXPIRED", old_deadline)
        assert state(302) == ("RUNNING", b"A", 1, old_deadline), "expired renewal changed task"
        new = claim(b, b"B", 10_000_000)
        assert new == Ticket(302, b"B", 2)
        current_deadline = state(302)[3]
        assert renew(a, old, 8_000_000) == ("STALE", None)
        assert state(302) == ("RUNNING", b"B", 2, current_deadline)
        assert finish(a, old, b"stale") == "STALE"
        assert finish(b, new, b"reclaimed") == "COMMITTED"
        assert sql(observer, "SELECT task_id,epoch,receipt FROM ship_receipt ORDER BY task_id") == (
            (301, 1, b"renewed"), (302, 2, b"reclaimed"))
        print("302: renewal waited past expiry, refused before any reclaim; B reclaimed epoch 2, one receipt")

        add(303)
        control = claim(a, b"A")
        assert control == Ticket(303, b"A", 1)

        def unsafe(conn):
            conn.begin()
            try:
                with conn.cursor() as c:
                    return c.execute("""
                        UPDATE ship_task SET next_claim_at=TIMESTAMPADD(MICROSECOND,8000000,UTC_TIMESTAMP(6))
                        WHERE id=%s AND worker=%s AND epoch=%s AND routing_state='RUNNING'
                          AND next_claim_at>UTC_TIMESTAMP(6)
                    """, (control.id, control.worker, control.epoch))
            finally:
                conn.rollback()

        assert wait_over_deadline(observer, b, cfg, control, unsafe) == 1
        assert state(303)[:3] == ("RUNNING", b"A", 1)
        assert claim(b, b"B") == Ticket(303, b"B", 2), "unsafe control was not rolled back"
        print("303 negative control: one UPDATE targets and extends a lease that expired while waiting; rolled back")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    mode = sys.argv[1]
    fixture["main"](*(Path(p).resolve() for p in sys.argv[2:]),
                    exercise=exercise_renew if mode == "--renew" else exercise)
