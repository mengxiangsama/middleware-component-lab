"""Multi-line orders on the disposable PostgreSQL server started by verify.py."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

from paged_close import Batch, Cursor, close_one, require_idle, scan_page
from verify_paging import observe_wait, states, stock

HERE = Path(__file__).resolve().parent
MULTI = (HERE / "multi_close.sql").read_text()
DUE = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
EMPTY = Batch((), (), (), None)


def add(con, order, lines, *, due=DUE):
    with con.transaction():
        con.execute("INSERT INTO orders VALUES (%s, 'PENDING', %s, %s)",
                    (order, due, len(lines)))
        for number, (sku, units) in enumerate(lines, 1):
            con.execute("INSERT INTO reservation VALUES (%s, %s, %s, %s)",
                        (order, number, sku, units))


def close(con, name):
    return close_one(con, name, DUE, 6000, close_sql=MULTI)


def sweep(con, ms=6000):
    return scan_page(con, Cursor(DUE), lock_ms=ms, close_sql=MULTI)


def lock_b(con):
    assert con.execute("SELECT sku FROM inventory WHERE sku='B' FOR UPDATE").fetchone() == ("B",)


def opposite_order(gate, x, y, duplicate, observer):
    add(observer, "X", [("B", 4), ("A", 2), ("A", 1)])
    add(observer, "Y", [("A", 5), ("B", 1)])
    with ThreadPoolExecutor(max_workers=3) as pool:
        with gate.transaction():
            lock_b(gate)
            first = pool.submit(close, x, "X")
            observe_wait(observer, first, x.info.backend_pid, gate.info.backend_pid)
            # X must already own A despite B being its first reservation line.
            try:
                observer.execute("SELECT * FROM inventory WHERE sku='A' FOR UPDATE NOWAIT")
            except psycopg.errors.LockNotAvailable:
                pass
            else:
                raise AssertionError("X did not take A before waiting for B")
            second = pool.submit(close, y, "Y")
            observe_wait(observer, second, y.info.backend_pid, x.info.backend_pid)
            replay = pool.submit(close, duplicate, "X")
            observe_wait(observer, replay, duplicate.info.backend_pid, x.info.backend_pid)
            assert stock(observer) == {"A": 10, "B": 20}
            assert states(observer) == {"X": "PENDING", "Y": "PENDING"}
        assert first.result(timeout=7) == "closed"
        assert second.result(timeout=7) == "closed"
        assert replay.result(timeout=7) == "unchanged"
    assert states(observer) == {"X": "CLOSED", "Y": "CLOSED"}
    assert close(y, "X") == close(x, "Y") == "unchanged"
    assert stock(observer) == {"A": 18, "B": 25}
    print("PASS X(B,A,A), Y(A,B): Y and duplicate wait for X, X waits for B; A=18 B=25, replay unchanged")


def timeout_and_retry(gate, worker, observer):
    add(observer, "retry", [("B", 3), ("A", 2)])
    add(observer, "later", [("A", 9)], due=DUE + timedelta(microseconds=1))
    original = worker.execute("SHOW lock_timeout").fetchone()
    with gate.transaction():
        lock_b(gate)
        assert sweep(worker, 100) == Batch((), (), ("retry",), None)
        require_idle(worker)
        assert worker.execute("SHOW lock_timeout").fetchone() == original
        assert states(observer)["retry"] == "PENDING"
        assert stock(observer) == {"A": 18, "B": 25}
        # A is also unlocked after rollback, while B remains locked.
        observer.execute("SELECT * FROM inventory WHERE sku='A' FOR UPDATE NOWAIT")
    assert sweep(worker) == Batch(("retry",), (), (), None)
    assert sweep(worker) == EMPTY
    assert states(observer)["retry"] == "CLOSED"
    assert close(worker, "later") == "unchanged" and states(observer)["later"] == "PENDING"
    assert stock(observer) == {"A": 20, "B": 28}
    print("PASS B timeout: PENDING A=18 B=25; rescan CLOSED A=20 B=28 once, later pending")


def payment_wins(payer, worker, observer):
    add(observer, "paid", [("B", 2), ("A", 1)])
    with ThreadPoolExecutor(max_workers=1) as pool:
        with payer.transaction():
            assert payer.execute("UPDATE orders SET status='PAID' "
                                 "WHERE id='paid' AND status='PENDING'").rowcount == 1
            pending = pool.submit(sweep, worker)
            observe_wait(observer, pending, worker.info.backend_pid, payer.info.backend_pid)
        assert pending.result(timeout=7) == Batch((), ("paid",), (), None)
    assert states(observer)["paid"] == "PAID" and sweep(worker) == EMPTY
    assert stock(observer) == {"A": 20, "B": 28}
    print("PASS payment committed during scan: PAID A=20 B=28, no release")


def incomplete_order(worker, observer):
    add(observer, "broken", [("A", 4), ("B", 5)])
    # Deliberately break the immutable snapshot contract before scanning.
    observer.execute("DELETE FROM reservation WHERE order_id='broken' AND line_no=2")
    try:
        sweep(worker)
    except psycopg.errors.RaiseException as exc:
        assert "reservation count mismatch" in str(exc)
    else:
        raise AssertionError("partial release committed")
    require_idle(worker)
    assert states(observer)["broken"] == "PENDING"
    assert stock(observer) == {"A": 20, "B": 28}
    # Only for this isolated fixture: restore the known original line.
    observer.execute("INSERT INTO reservation VALUES ('broken', 2, 'B', 5)")
    assert sweep(worker) == Batch(("broken",), (), (), None)
    assert sweep(worker) == EMPTY
    assert states(observer)["broken"] == "CLOSED" and stock(observer) == {"A": 24, "B": 33}
    print("PASS missing line: rollback PENDING A=20 B=28; repaired CLOSED A=24 B=33 once")


def check_multi(config):
    with psycopg.connect(**config, autocommit=True) as setup:
        setup.execute("CREATE SCHEMA multi")
        setup.execute("SET search_path TO multi")
        setup.execute((HERE / "multi_schema.sql").read_text())
        setup.execute("INSERT INTO inventory VALUES ('A',10),('B',20)")
    opts = dict(config, autocommit=True, options="-c search_path=multi -c statement_timeout=9000")
    with (psycopg.connect(**opts) as gate, psycopg.connect(**opts) as x,
          psycopg.connect(**opts) as y, psycopg.connect(**opts) as duplicate,
          psycopg.connect(**opts) as observer):
        assert x.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        opposite_order(gate, x, y, duplicate, observer)
        timeout_and_retry(gate, x, observer)
        payment_wins(gate, x, observer)
        incomplete_order(x, observer)
