"""Exercise replay, quantity conflicts and real lock waits on the batch fixture."""
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

from psycopg import errors

from receipts import MIGRATION, accept_receipt, process


def rejected(error, action, message=None):
    try:
        action()
    except error as exc:
        if message:
            assert str(exc) == message, str(exc)
    else:
        raise AssertionError("expected " + (message or error.__name__))


def blocked(observer, waiter, holder):
    end = monotonic() + 2
    while monotonic() < end:
        blockers = observer.execute("SELECT pg_blocking_pids(%s)", (waiter.info.backend_pid,)).fetchone()[0]
        if holder.info.backend_pid in blockers:
            return
        sleep(0.01)
    raise AssertionError("worker never blocked on the uncommitted receipt")


def verify_receipts(writer, worker, other, observer, enqueue, notices, legacy_claim):
    def ledger():
        return observer.execute(
            "SELECT id, parcels FROM shipment_local_receipt WHERE id >= 200 ORDER BY id"
        ).fetchall()

    def open_rows():
        return observer.execute(
            """SELECT id, parcels, review_queued, review_posted FROM shipment_pending
               WHERE id >= 200 AND done_at IS NULL ORDER BY id"""
        ).fetchall()

    # Existing evidence may come from a prior import. Reopening a pending row
    # does not authorize us to overwrite the original receipt.
    writer.execute("INSERT INTO shipment_local_receipt VALUES (201,9), (202,3)")
    with writer.transaction():
        for ticket, count in [(201, 2), (202, 3), (203, 4)]:
            enqueue(ticket, count)
    assert notices() == ["wake"]
    for _ in range(2):
        rejected(errors.UniqueViolation, lambda: legacy_claim(3))
        assert ledger() == [(201, 9), (202, 3)]
        assert observer.execute(
            "SELECT count(*) FROM shipment_pending WHERE done_at IS NULL").fetchone() == (3,)
    print("BATCH legacy=23505x2 unfinished=3 missing=203")

    writer.execute(MIGRATION)
    original = [(201, 2, None, None), (202, 3, None, None), (203, 4, None, None)]
    # Fail the last status write after inserting 203 and classifying both old receipts.
    writer.execute("""ALTER TABLE shipment_pending ADD CONSTRAINT stop_test
                      CHECK (id <> 203 OR done_at IS NULL)""")
    rejected(errors.CheckViolation, lambda: process(worker, 3))
    assert open_rows() == original and ledger() == [(201, 9), (202, 3)]
    writer.execute("ALTER TABLE shipment_pending DROP CONSTRAINT stop_test")
    assert process(worker, 3) == {201: "REVIEW", 202: "REPLAY", 203: "NEW"}, "classification"
    assert open_rows() == [(201, 2, 2, 9)], "review must stay open"
    assert ledger() == [(201, 9), (202, 3), (203, 4)], "original receipt changed"
    assert process(worker, 3) == {}, "review must not re-enter the batch"
    print("BATCH rollback=clean 201=REVIEW(2/9) 202=REPLAY(3) 203=NEW(4) rescan=empty")

    def approve(ref="case-201"):
        return accept_receipt(worker, 201, 2, 9, ref)

    rejected(ValueError, lambda: approve(" "), "approval required")
    rejected(ValueError, lambda: accept_receipt(worker, 201, 3, 9, "case-201"),
             "approval does not match review")
    # Fault injection only. Normal writers must never edit the original facts.
    writer.execute("UPDATE shipment_pending SET parcels=5 WHERE id=201")
    rejected(ValueError, approve, "approval does not match review")
    writer.execute("UPDATE shipment_pending SET parcels=2 WHERE id=201")
    writer.execute("UPDATE shipment_local_receipt SET parcels=8 WHERE id=201")
    rejected(ValueError, approve, "receipt changed")
    writer.execute("UPDATE shipment_local_receipt SET parcels=9 WHERE id=201")
    with ThreadPoolExecutor(max_workers=2) as pool:
        with writer.transaction():
            writer.execute("SELECT id FROM shipment_pending WHERE id=201 FOR UPDATE")
            one = pool.submit(approve)
            two = pool.submit(accept_receipt, other, 201, 2, 9, "case-201")
            # Both must wait, either for the writer or behind the first waiter.
            end = monotonic() + 2
            while monotonic() < end:
                if all(observer.execute("SELECT cardinality(pg_blocking_pids(%s))",
                                        (c.info.backend_pid,)).fetchone()[0] > 0
                       for c in (worker, other)):
                    break
                sleep(0.01)
            else:
                raise AssertionError("expected two blocked approvals")
        assert sorted([one.result(timeout=5), two.result(timeout=5)]) == ["CORRECTED", "REPLAY"]
    assert approve() == "REPLAY", "same approval should replay"
    rejected(ValueError, lambda: approve("case-other"), "approval does not match review")
    assert open_rows() == []
    assert observer.execute(
        """SELECT parcels, review_queued, review_posted, approval_ref
           FROM shipment_pending WHERE id=201""").fetchone() == (9, 2, 9, "case-201")
    print("BATCH stale=refused 201=CORRECTED+REPLAY retry=REPLAY audit=2/9/case-201")

    with writer.transaction():
        enqueue(204, 5)
        enqueue(205, 6)
        enqueue(206, 7)
    assert notices() == ["wake"]
    other.execute("SET lock_timeout = '1200ms'")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with writer.transaction():
            writer.execute("INSERT INTO shipment_local_receipt VALUES (204,8)")
            waiting = pool.submit(process, worker, 1)
            blocked(observer, worker, writer)
            assert process(other, 1) == {205: "NEW"}, "second worker failed to skip busy row"
            assert ledger()[-1] == (205, 6)
        assert waiting.result(timeout=5) == {204: "REVIEW"}
        with writer.transaction(force_rollback=True):
            writer.execute("INSERT INTO shipment_local_receipt VALUES (206,8)")
            waiting = pool.submit(process, worker, 1)
            blocked(observer, worker, writer)
        assert waiting.result(timeout=5) == {206: "NEW"}
    assert open_rows() == [(204, 5, 5, 8)]
    assert ledger() == [(201, 9), (202, 3), (203, 4), (204, 8), (205, 6), (206, 7)]
    print("BATCH writerCommit=204:REVIEW(5/8) parallel=205:NEW(6) writerRollback=206:NEW(7)")

    # Simulate an insert suppressed by a trigger. No visible receipt means no success.
    enqueue(207, 10)
    writer.execute("""
        CREATE FUNCTION suppress_insert() RETURNS trigger LANGUAGE plpgsql
            AS 'BEGIN RETURN NULL; END';
        CREATE TRIGGER suppress BEFORE INSERT ON shipment_local_receipt
            FOR EACH ROW EXECUTE FUNCTION suppress_insert();
    """)
    rejected(RuntimeError, lambda: process(worker, 1), "missing receipt")
    assert open_rows()[-1] == (207, 10, None, None) and len(ledger()) == 6
    writer.execute("DROP TRIGGER suppress ON shipment_local_receipt")
    assert process(worker, 1) == {207: "NEW"}
    assert process(other, 100) == {} and open_rows() == [(204, 5, 5, 8)]
    assert len(ledger()) == 7 and ledger()[-1] == (207, 10)
    rejected(ValueError, lambda: process(worker, 0), "batch size must be 1..100")
    with worker.transaction():
        rejected(ValueError, lambda: process(worker, 1), "use an idle autocommit connection for each worker")
    print("BATCH missing=rollback repaired=207:NEW(10) receipts=7 unresolved=204")
