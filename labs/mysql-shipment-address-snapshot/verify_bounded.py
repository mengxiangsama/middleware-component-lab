"""Real InnoDB interleavings. No broker, timer, address data or carrier."""
from contextlib import closing

import pymysql

from bounded_sweep import Cursor, sweep_page
from check import HERE, accept, mark_unknown, prepare, replace_destination
from destination_wakeup import body, consume
from verify import execute as sql
from verify_sweep import recover


def moving_tail(writer, worker):
    # A delayed low ID appears behind an existing cursor. Each page fills again.
    assert accept(writer, 100, 7) == "QUEUED"
    _, after = recover(worker, page_size=1, max_pages=1)
    assert after == 100
    assert accept(writer, 99, 7) == "QUEUED"
    for new in (101, 102, 103):
        assert accept(writer, new, 7) == "QUEUED"
        rows, after = recover(worker, page_size=1, max_pages=1, after=after)
        assert after == new and rows == [(new, 1, ("FIRST_INTENT", 1, b"A"))]
    assert sql(worker, "SELECT shipment_id FROM shipment WHERE state='QUEUED'") == ((99,),)
    assert sweep_page(worker, page_size=1) == ([(99, 1, ("FIRST_INTENT", 1, b"A"))], None)
    print("CONTROL moving tail: cursor 100 -> 103, late 99 still queued; fresh pass recovered 99")


def committed_edit(writer, worker):
    for shipment in (201, 202, 203):
        assert accept(writer, shipment, 7) == "QUEUED"
    positions = []

    def during_edit():
        # The writer has staged B/v2, while the worker can still see committed A/v1.
        try:
            recover(worker, page_size=2, max_pages=1)
        except pymysql.err.OperationalError as exc:
            assert exc.args[0] == 1205
        else:
            raise AssertionError("expected the old scan to hit a real lock wait timeout")
        assert not sql(worker, "SELECT 1 FROM handoff_intent WHERE shipment_id IN (201,202)")
        print("CONTROL blocking sweep: 1205 on 201, no intent for 202")

        rows, cursor = sweep_page(worker, page_size=2)
        assert rows == [(201, 1, "DEFERRED"), (202, 1, ("FIRST_INTENT", 1, b"A"))]
        assert cursor == Cursor(202, 203)
        positions.append(cursor)
        # Replaying a page after losing the scheduler cursor must not issue 202 twice.
        assert sweep_page(worker, page_size=1) == ([(201, 1, "DEFERRED")], Cursor(201, 203))
        assert not sql(worker, "SELECT 1 FROM handoff_intent WHERE shipment_id=201")
        print("PASS busy: 201 deferred, 202/A committed, cursor=(202,203)")

    assert replace_destination(writer, 201, 7, 1, b"B", staged=during_edit) == "EDITED"
    assert accept(writer, 204, 7) == "QUEUED"
    assert sweep_page(worker, page_size=1, cursor=positions[0]) == (
        [(203, 1, ("FIRST_INTENT", 1, b"A"))], None)
    assert sql(worker, """SELECT shipment_id,revision FROM shipment
                          WHERE state='QUEUED' ORDER BY shipment_id""") == ((201, 2), (204, 1))
    assert consume(worker, body(201, 1)) == "STALE"
    assert accept(writer, 205, 7) == "QUEUED"
    assert sweep_page(worker, page_size=1) == ([(201, 2, ("FIRST_INTENT", 2, b"B"))], Cursor(201, 205))
    assert consume(worker, body(201, 2)) == ("READBACK", "HANDOFF", 2, b"B")
    assert mark_unknown(writer, 201, b"s:201:r:2") == 1
    assert consume(worker, body(201, 2)) == ("READBACK", "UNKNOWN", 2, b"B")
    # Restart from the head. Neither UNKNOWN nor the other committed rows are candidates.
    assert sweep_page(worker, page_size=10) == (
        [(204, 1, ("FIRST_INTENT", 1, b"A")), (205, 1, ("FIRST_INTENT", 1, b"A"))], None)
    print("PASS wrap: stopped at 203 despite 204; next pass 201/B/v2 before 205, UNKNOWN readback only")


def rolled_back_edit(writer, worker):
    assert accept(writer, 301, 7) == "QUEUED"

    class AbortEdit(Exception):
        pass

    def abort():
        assert sweep_page(worker, page_size=1) == ([(301, 1, "DEFERRED")], None)
        raise AbortEdit

    try:
        replace_destination(writer, 301, 7, 1, b"C", staged=abort)
    except AbortEdit:
        pass
    else:
        raise AssertionError("expected rollback")
    assert sweep_page(worker, page_size=1) == ([(301, 1, ("FIRST_INTENT", 1, b"A"))], None)
    assert sql(worker, "SELECT revision FROM shipment_destination WHERE shipment_id=301") == ((1,),)
    print("PASS rollback: full page deferred at ceiling; next pass 301/A/v1, C absent")


def competing_worker(writer, worker):
    # A second worker consumes the last candidate while the first is between pages.
    for shipment in (401, 402):
        assert accept(writer, shipment, 7) == "QUEUED"
    rows, cursor = sweep_page(worker, page_size=1)
    assert rows == [(401, 1, ("FIRST_INTENT", 1, b"A"))] and cursor == Cursor(401, 402)
    assert accept(writer, 403, 7) == "QUEUED"

    def while_preparing():
        assert sweep_page(worker, page_size=1, cursor=cursor) == ([(402, 1, "DEFERRED")], None)

    assert consume(writer, body(402, 1), before_commit=while_preparing) == ("FIRST_INTENT", 1, b"A")
    # Lost reply: repeat the previous segment. An empty range must not pull 403 into this pass.
    assert sweep_page(worker, page_size=1, cursor=cursor) == ([], None)
    assert sql(worker, "SELECT shipment_id FROM shipment WHERE state='QUEUED'") == ((403,),)
    assert consume(worker, body(402, 1)) == ("READBACK", "HANDOFF", 1, b"A")
    assert sweep_page(worker, page_size=1) == ([(403, 1, ("FIRST_INTENT", 1, b"A"))], None)
    print("PASS competition: 402 claimed once, replay ends at empty range, 403 waits for fresh pass")


def guard_inputs(worker):
    def rejected(**kwargs):
        try:
            sweep_page(worker, **kwargs)
        except ValueError:
            return
        raise AssertionError("unsafe scan accepted")

    rejected(page_size=True)
    rejected(page_size=101)
    rejected(page_size=1, cursor=Cursor(10, 9))
    worker.begin()
    try:
        sql(worker, "INSERT INTO member_address VALUES(8,'D')")
        rejected(page_size=1)
    finally:
        worker.rollback()
    assert not sql(worker, "SELECT 1 FROM member_address WHERE member_id=8")
    assert prepare(worker, 999, 1, b"absent", skip_locked=True) == "DEFERRED"
    assert prepare(worker, 999, 1, b"absent") == "NOT_FOUND"
    worker.autocommit(False)
    try:
        rejected(page_size=1)
    finally:
        worker.autocommit(True)
    print("PASS guards: invalid budgets/cursor rejected, caller transaction preserved, absent row deferred")


def exercise(cfg):
    with closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as worker:
        version, isolation = sql(worker, "SELECT VERSION(), @@transaction_isolation")[0]
        assert (version, isolation) == ("8.4.13", "REPEATABLE-READ")
        assert sql(worker, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        print(f"MySQL {version}, {isolation}, TLS, PyMySQL {pymysql.VERSION_STRING}")
        sql(writer, "CREATE DATABASE bounded_address")
        for db in (writer, worker):
            sql(db, "USE bounded_address")
        for ddl in filter(str.strip, (HERE / "schema.sql").read_text().split(";")):
            sql(writer, ddl)
        sql(writer, "ALTER TABLE shipment ADD INDEX sweep_queue(state,shipment_id,revision)")
        sql(writer, "INSERT INTO member_address VALUES (7,'A')")
        sql(worker, "SET SESSION innodb_lock_wait_timeout=1")
        guard_inputs(worker)
        moving_tail(writer, worker)
        committed_edit(writer, worker)
        rolled_back_edit(writer, worker)
        assert sweep_page(worker, page_size=10) == ([], None)
        assert sql(worker, """SELECT shipment_id,revision,address_ref,operation_id
                              FROM handoff_intent JOIN shipment_destination USING(shipment_id,revision)
                              WHERE shipment_id>=201 ORDER BY shipment_id""") == (
            (201, 2, b"B", b"s:201:r:2"), (202, 1, b"A", b"s:202:r:1"),
            (203, 1, b"A", b"s:203:r:1"), (204, 1, b"A", b"s:204:r:1"),
            (205, 1, b"A", b"s:205:r:1"), (301, 1, b"A", b"s:301:r:1"))
        competing_worker(writer, worker)
        assert sweep_page(worker, page_size=10) == ([], None)
        assert sql(worker, "SELECT COUNT(*) FROM handoff_intent") == ((14,),)
        print("PASS final: 14 intents, 201/B/v2 and 301/A/v1 verified, queue empty")
        # The shared fixture uses a signed column. A zero ID must never disappear behind after=0.
        assert accept(writer, 0, 7) == "QUEUED"
        try:
            sweep_page(worker, page_size=10)
        except ValueError as exc:
            assert str(exc) == "nonpositive queued shipment ID"
        else:
            raise AssertionError("invalid ID silently skipped")
        print("PASS separate invalid fixture: zero ID stops a fresh pass")
