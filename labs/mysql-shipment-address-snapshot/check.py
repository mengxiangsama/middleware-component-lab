"""Use only A/B/C tokens and local MySQL. No carrier sends."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

from verify import execute as sql, interrupt, main, tx


HERE = Path(__file__).resolve().parent


def accept(db, shipment, member):
    with tx(db):
        default = sql(db, "SELECT address_ref FROM member_address WHERE member_id=%s FOR SHARE", (member,))
        if not default:
            return "NO_ADDRESS"
        sql(db, "INSERT INTO shipment VALUES (%s,%s,1,'QUEUED')", (shipment, member))
        sql(db, "INSERT INTO shipment_destination VALUES (%s,1,%s)", (shipment, default[0][0]))
    return "QUEUED"


def replace_destination(db, shipment, member, expected, address, *, before=None, staged=None):
    with tx(db):
        if before:
            before(sql(db, "SELECT CONNECTION_ID()")[0][0])
        rows = sql(db, """SELECT revision,state FROM shipment
                          WHERE shipment_id=%s AND member_id=%s FOR UPDATE""", (shipment, member))
        if not rows:
            return "NOT_FOUND"
        rev, state = rows[0]
        if state != "QUEUED":
            return "RECONCILE_FIRST"
        if rev != expected:
            return "STALE"
        sql(db, "INSERT INTO shipment_destination VALUES (%s,%s,%s)", (shipment, rev+1, address))
        sql(db, "UPDATE shipment SET revision=revision+1 WHERE shipment_id=%s", (shipment,))
        if staged:
            staged()
    return "EDITED"


def prepare(db, shipment, queued_revision, operation, *, before=None, staged=None, skip_locked=False):
    with tx(db):
        if before:
            before(sql(db, "SELECT CONNECTION_ID()")[0][0])
        # Only the background sweep may defer a busy shipment. Never skip intent locks.
        lock = "SELECT revision,state FROM shipment WHERE shipment_id=%s FOR UPDATE"
        rows = sql(db, lock + (" SKIP LOCKED" if skip_locked else ""), (shipment,))
        if not rows:
            # SKIP LOCKED cannot distinguish an absent row from a busy one.
            return "DEFERRED" if skip_locked else "NOT_FOUND"
        revision, state = rows[0]
        intent = sql(db, """SELECT i.operation_id,i.revision,s.address_ref
                            FROM handoff_intent i JOIN shipment_destination s USING (shipment_id,revision)
                            WHERE i.shipment_id=%s FOR UPDATE""", (shipment,))
        if intent:
            old_operation, old_revision, destination = intent[0]
            if operation == old_operation:
                if queued_revision != old_revision:
                    return "KEY_CONFLICT"
                # Returns a readback only: it never authorizes a second call.
                return "READBACK", state, old_revision, destination
            return "RECONCILE_FIRST"
        if state != "QUEUED" or revision != queued_revision:
            return "STALE"
        address, = sql(db, """SELECT address_ref FROM shipment_destination
                             WHERE shipment_id=%s AND revision=%s FOR UPDATE""", (shipment, revision))[0]
        try:
            sql(db, "INSERT INTO handoff_intent VALUES (%s,%s,%s)", (shipment, operation, revision))
        except pymysql.err.IntegrityError as error:
            if error.args[0] == 1062:
                return "KEY_CONFLICT"
            raise
        sql(db, "UPDATE shipment SET state='HANDOFF' WHERE shipment_id=%s", (shipment,))
        if staged:
            staged()
    return "FIRST_INTENT", revision, address


def mark_unknown(db, shipment, operation):
    with db.cursor() as cur:
        return cur.execute("""UPDATE shipment s JOIN handoff_intent i USING (shipment_id)
                              SET s.state='UNKNOWN'
                              WHERE s.shipment_id=%s AND i.operation_id=%s AND s.state='HANDOFF'""",
                           (shipment, operation))


def race(cfg, a, observer, winner, loser):
    started = Queue()
    owner = sql(a, "SELECT CONNECTION_ID()")[0][0]

    with ThreadPoolExecutor(max_workers=1) as pool:
        tasks = []

        def wait_in_db():
            def second():
                with closing(pymysql.connect(**cfg)) as db:
                    return loser(db, started.put)

            tasks.append(pool.submit(second))
            waiter = started.get(timeout=3)
            deadline = time.monotonic() + 4
            while not sql(observer, """
                SELECT 1 FROM performance_schema.data_lock_waits w
                JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                WHERE l.OBJECT_SCHEMA='ship_address' AND l.OBJECT_NAME='shipment'
                  AND r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
            """, (waiter, owner)):
                if tasks[0].done() or time.monotonic() > deadline:
                    raise AssertionError("expected actual shipment lock wait")
                time.sleep(.025)

        first = winner(a, wait_in_db)
        return first, tasks[0].result(timeout=5)


def exercise(cfg, _data, *, expected_version="8.0.46"):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == ((expected_version,),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE ship_address")
    cfg = dict(cfg, database="ship_address")
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
        for statement in filter(str.strip, (HERE / "schema.sql").read_text().split(";")):
            sql(db, statement)
        sql(db, "INSERT INTO member_address VALUES (7,'A')")
        for shipment in (101,102,103):
            assert accept(db, shipment, 7) == "QUEUED"
        sql(db, "UPDATE member_address SET address_ref='B' WHERE member_id=7")
        assert accept(db, 104, 7) == "QUEUED"
        assert accept(db, 105, 99) == "NO_ADDRESS"
        assert prepare(db, 101, 1, b"original") == ("FIRST_INTENT",1,b"A")
        sql(db, "UPDATE member_address SET address_ref='C' WHERE member_id=7")
        assert prepare(db, 101, 1, b"original") == ("READBACK","HANDOFF",1,b"A")
        assert prepare(db, 101, 2, b"original") == "KEY_CONFLICT"
        assert prepare(db, 104, 1, b"original") == "KEY_CONFLICT"
        assert prepare(db, 104, 1, b"next") == ("FIRST_INTENT",1,b"B")
        print("accepted A stays A through default B/C and replay; later accepted shipment uses B")

        assert replace_destination(db, 102, 99, 1, b"B") == "NOT_FOUND"
        assert race(
            cfg, db, observer,
            lambda a, staged: replace_destination(a, 102, 7, 1, b"B", staged=staged),
            lambda b, before: prepare(b, 102, 1, b"old-queued", before=before),
        ) == ("EDITED", "STALE")
        assert replace_destination(db, 102, 7, 1, b"C") == "STALE"
        assert not sql(observer, "SELECT 1 FROM handoff_intent WHERE shipment_id=102")
        assert prepare(db, 102, 2, b"authorized-edit") == ("FIRST_INTENT",2,b"B")
        print("edit wins actual row lock: stale revision 1 records no intent; revision 2 binds B")

        assert race(
            cfg, db, observer,
            lambda a, staged: prepare(a, 103, 1, b"inflight", staged=staged),
            lambda b, before: replace_destination(b, 103, 7, 1, b"B", before=before),
        ) == (("FIRST_INTENT",1,b"A"), "RECONCILE_FIRST")
        assert mark_unknown(db, 103, b"wrong") == 0
        assert mark_unknown(db, 103, b"inflight") == 1
        assert replace_destination(db, 103, 7, 1, b"B") == "RECONCILE_FIRST"
        assert prepare(db, 103, 1, b"new-key") == "RECONCILE_FIRST"
        assert prepare(db, 103, 1, b"inflight") == ("READBACK","UNKNOWN",1,b"A")
        assert sql(observer, """SELECT d.shipment_id,d.revision,d.address_ref FROM handoff_intent i
                                JOIN shipment_destination d USING (shipment_id,revision)
                                ORDER BY d.shipment_id""") == (
            (101,1,b"A"),(102,2,b"B"),(103,1,b"A"),(104,1,b"B"))
        print("worker wins actual row lock: A stays bound; UNKNOWN refuses edit/recreate, original reference survives")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
