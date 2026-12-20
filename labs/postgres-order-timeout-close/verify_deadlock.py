"""Exercise real PostgreSQL deadlocks on the disposable server in verify.py."""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue

import psycopg

from paged_close import Batch, Cursor, DeadlockRetry, require_idle, scan_page
from verify_multi import DUE, EMPTY, HERE, MULTI, add, lock_b
from verify_paging import observe_wait, states, stock


def sweep(worker, policy=None, *, cursor=Cursor(DUE), lock_ms=6000):
    return scan_page(worker, cursor, page_size=2, lock_ms=lock_ms,
                     close_sql=MULTI, deadlock_retry=policy)


def cycle(pool, gate, worker, observer, pending):
    # The other writer owns B. The close transaction holds A while waiting for B.
    other, closer = gate.info.backend_pid, worker.info.backend_pid
    observe_wait(observer, pending, closer, other)
    # Roll back this savepoint to free A but retain the outer lock on B.
    with gate.transaction(force_rollback=True):
        reverse = pool.submit(gate.execute, "SELECT sku FROM inventory WHERE sku='A' FOR UPDATE")
        observe_wait(observer, reverse, other, closer)
        assert reverse.result(timeout=7).fetchone() == ("A",)


def original_behavior(pool, gate, worker, observer):
    add(observer, "D1", [("B", 3), ("A", 2)])
    with gate.transaction():
        lock_b(gate)
        pending = pool.submit(sweep, worker)
        cycle(pool, gate, worker, observer, pending)
        try:
            pending.result(timeout=4)
        except psycopg.errors.DeadlockDetected as exc:
            assert exc.sqlstate == "40P01"
        else:
            raise AssertionError("default mode swallowed a deadlock")
    require_idle(worker)
    assert states(observer) == {"D1": "PENDING"}
    assert stock(observer) == {"A": 10, "B": 20, "C": 30}
    print("PASS default: both wait edges observed; 40P01 propagated; D1 PENDING A=10 B=20")


def conflict(pool, gate, worker, observer, order, *, pay=False, exhaust=False):
    events, proceed = Queue(), Queue()

    def report(name, code, attempt, again):
        # Only coordinate *after* a real server error, outside the transaction.
        require_idle(worker)
        events.put((name, code, attempt, again))
        proceed.get(timeout=8)

    initial = stock(observer)
    with gate.transaction():
        lock_b(gate)
        pending = pool.submit(sweep, worker, DeadlockRetry(1, report))
        cycles = 2 if exhaust else 1
        for attempt in range(1, cycles + 1):
            cycle(pool, gate, worker, observer, pending)
            assert events.get(timeout=3) == (order, "40P01", attempt, attempt == 1)
            # Neither the CLOSED transition nor the first inventory update persisted.
            assert states(observer)[order] == "PENDING" and stock(observer) == initial
            observer.execute("SELECT sku FROM inventory WHERE sku='A' FOR UPDATE NOWAIT")
            if pay:
                assert observer.execute("UPDATE orders SET status='PAID' "
                                        "WHERE id=%s AND status='PENDING'", (order,)).rowcount == 1
            if exhaust:
                proceed.put(None)
        if exhaust:
            # A healthy order in this page must finish even while B stays locked.
            result = pending.result(timeout=5)
    if not exhaust:
        proceed.put(None)
        result = pending.result(timeout=7)
    assert events.empty()
    require_idle(worker)
    return result


def recovery(pool, gate, worker, observer):
    assert conflict(pool, gate, worker, observer, "D1") == Batch(("D1",), (), (), None)
    assert states(observer)["D1"] == "CLOSED"
    assert sweep(worker) == EMPTY and stock(observer) == {"A": 12, "B": 23, "C": 30}
    print("PASS retry: D1 CLOSED A=12 B=23 once; repeat empty")

    add(observer, "D2", [("A", 7), ("B", 9)])
    assert conflict(pool, gate, worker, observer, "D2", pay=True) == Batch((), ("D2",), (), None)
    assert states(observer)["D2"] == "PAID"
    assert stock(observer) == {"A": 12, "B": 23, "C": 30}
    print("PASS payment between attempts: D2 PAID, retry unchanged A=12 B=23")

    add(observer, "D3", [("A", 4), ("B", 5)])
    add(observer, "D4", [("C", 1)])
    add(observer, "D5", [("C", 2)])
    page = conflict(pool, gate, worker, observer, "D3", exhaust=True)
    assert page == Batch(("D4",), (), ("D3",), Cursor(DUE, (DUE, "D4")))
    assert states(observer)["D3"] == "PENDING"
    assert stock(observer) == {"A": 12, "B": 23, "C": 31}
    assert sweep(worker, cursor=page.resume) == Batch(("D5",), (), (), None)
    assert stock(observer) == {"A": 12, "B": 23, "C": 33}
    assert sweep(worker) == Batch(("D3",), (), (), None)
    assert sweep(worker) == EMPTY and stock(observer) == {"A": 16, "B": 28, "C": 33}
    assert states(observer) == {"D1": "CLOSED", "D2": "PAID", "D3": "CLOSED",
                                "D4": "CLOSED", "D5": "CLOSED"}
    print("PASS 40P01 twice: D3 deferred; D4 closed in same page; D5 next; "
          "restart closed D3 once A=16 B=28 C=33")


def other_errors(gate, worker, observer):
    events = []
    policy = DeadlockRetry(1, lambda *event: events.append(event))
    add(observer, "D6", [("A", 1), ("B", 1)])
    with gate.transaction():
        lock_b(gate)
        assert sweep(worker, policy, lock_ms=50) == Batch((), (), ("D6",), None)
    observer.execute("DELETE FROM reservation WHERE order_id='D6' AND line_no=2")
    try:
        sweep(worker, policy)
    except psycopg.errors.RaiseException as exc:
        assert exc.sqlstate == "P0001" and "reservation count mismatch" in str(exc)
    else:
        raise AssertionError("missing reservation was not surfaced")
    require_idle(worker)
    assert not events and states(observer)["D6"] == "PENDING"
    assert stock(observer) == {"A": 16, "B": 28, "C": 33}
    print("PASS timeout deferred; missing line raised P0001; no deadlock retries; D6 PENDING")


def check_deadlock(config):
    for invalid in (True, 0, -1, 4, 1.5):
        try:
            DeadlockRetry(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid deadlock retry budget")
    with psycopg.connect(**config, autocommit=True) as setup:
        setup.execute("CREATE SCHEMA retry_lab")
        setup.execute("SET search_path TO retry_lab")
        setup.execute((HERE / "multi_schema.sql").read_text())
        setup.execute("INSERT INTO inventory VALUES ('A',10),('B',20),('C',30)")
    opts = dict(config, autocommit=True, options="-c search_path=retry_lab -c statement_timeout=9000")
    with (psycopg.connect(**opts) as gate, psycopg.connect(**opts) as worker,
          psycopg.connect(**opts) as observer, ThreadPoolExecutor(max_workers=2) as pool):
        # Bias detection in the disposable sessions only. Real victims are not predictable.
        gate.execute("SET deadlock_timeout = '5s'")
        worker.execute("SET deadlock_timeout = '500ms'")
        assert worker.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        original = worker.execute("SHOW lock_timeout").fetchone()
        original_behavior(pool, gate, worker, observer)
        recovery(pool, gate, worker, observer)
        other_errors(gate, worker, observer)
        assert worker.execute("SHOW lock_timeout").fetchone() == original
