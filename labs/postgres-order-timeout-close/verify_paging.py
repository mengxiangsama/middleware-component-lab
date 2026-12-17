"""Run only in the temporary PostgreSQL instance started by verify.py."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import time

import psycopg

from paged_close import Batch, CLOSE, Cursor, close_one, scan_page

HERE = Path(__file__).resolve().parent
CUTOFF = datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)
LATER = CUTOFF + timedelta(microseconds=1)
HOT_IDS = tuple(f"P{i:03}" for i in range(1, 101))


def add(con, name, sku, units, at):
    con.execute("INSERT INTO orders VALUES (%s,'PENDING',%s,%s,%s,%s)",
                (name, at - timedelta(minutes=30), at, sku, units))


def stock(con):
    return dict(con.execute("SELECT sku, available FROM inventory"))


def states(con):
    return dict(con.execute("SELECT id, status FROM orders"))


def observe_wait(observer, waiting, pid, holder):
    deadline = time.monotonic() + 4
    while True:
        blocked_by = observer.execute("SELECT pg_blocking_pids(%s)", (pid,)).fetchone()[0]
        if holder in blocked_by:
            return
        if waiting.done() or time.monotonic() > deadline:
            raise AssertionError("competing transaction was not observed waiting")
        time.sleep(0.01)


def paid_during_page(payer, worker, observer):
    payer.execute("INSERT INTO inventory VALUES ('race', 30)")
    add(payer, "U001", "race", 4, CUTOFF)
    add(payer, "U002", "race", 1, CUTOFF)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with payer.transaction():
            assert payer.execute("UPDATE orders SET status='PAID' WHERE id='U001' AND status='PENDING'").rowcount == 1
            pid = worker.info.backend_pid
            pending = pool.submit(scan_page, worker, Cursor(CUTOFF), page_size=1, lock_ms=6000)
            observe_wait(observer, pending, pid, payer.info.backend_pid)
            assert states(observer)["U001"] == "PENDING"
        page = pending.result(timeout=7)
    assert page == Batch((), ("U001",), (), Cursor(CUTOFF, (CUTOFF, "U001")))
    assert states(observer)["U001"] == "PAID" and stock(observer)["race"] == 30
    assert scan_page(worker, page.resume) == Batch(("U002",), (), (), None)
    assert stock(observer)["race"] == 31
    print("PASS payment won during scan: U001 unchanged, cursor reached U002, stock=31")


def shared_increments(first, second, observer):
    # Separate orders returning quantities to the same row. Observe a real wait, not a sleep race.
    first.execute("INSERT INTO inventory VALUES ('pair', 20)")
    add(first, "X", "pair", 2, CUTOFF)
    add(first, "Y", "pair", 3, CUTOFF)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with first.transaction():
            assert first.execute(CLOSE, {"order_id": "X", "as_of": CUTOFF}).fetchone() == (22,)
            pid = second.info.backend_pid
            waiting = pool.submit(close_one, second, "Y", CUTOFF, 6000)
            observe_wait(observer, waiting, pid, first.info.backend_pid)
            assert stock(observer)["pair"] == 20
            assert states(observer)["X"] == states(observer)["Y"] == "PENDING"
        assert waiting.result(timeout=7) == "closed"
    assert states(observer)["X"] == states(observer)["Y"] == "CLOSED"
    assert close_one(first, "X", CUTOFF, 50) == close_one(second, "Y", CUTOFF, 50) == "unchanged"
    assert stock(observer)["pair"] == 25
    print("PASS two orders blocked on same SKU: 20 + 2 + 3 = 25, replay unchanged")


def check_paging(config):
    with psycopg.connect(**config, autocommit=True) as setup:
        setup.execute("CREATE SCHEMA paging")
        setup.execute("SET search_path TO paging")
        setup.execute((HERE / "schema.sql").read_text())
        setup.execute("INSERT INTO inventory VALUES ('hot',7),('cold',11),('late',5)")
        with setup.transaction():
            for name in HOT_IDS:
                add(setup, name, "hot", 1, CUTOFF)
            add(setup, "P101", "cold", 3, CUTOFF)
            add(setup, "P102", "cold", 2, LATER)
    options = dict(config, autocommit=True, options="-c search_path=paging")
    with (psycopg.connect(**options) as worker, psycopg.connect(**options) as blocker,
          psycopg.connect(**options) as observer):
        assert worker.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
        original_timeout = worker.execute("SHOW lock_timeout").fetchone()
        original = (HERE / "scan.sql").read_text()
        start = Cursor(CUTOFF)
        with blocker.transaction():
            blocker.execute("SELECT sku FROM inventory WHERE sku='hot' FOR UPDATE").fetchone()
            page = scan_page(worker, start, lock_ms=5)
            assert page == Batch((), (), HOT_IDS, Cursor(CUTOFF, (CUTOFF, "P100")))
            assert worker.execute("SHOW lock_timeout").fetchone() == original_timeout
            assert set(states(observer).values()) == {"PENDING"}
            assert stock(observer) == {"hot": 7, "cold": 11, "late": 5}
            for _ in range(2):
                front = worker.execute(original, {"as_of": CUTOFF}).fetchall()
                assert tuple(row[0] for row in front) == HOT_IDS
            print("PASS original LIMIT 100 repeats P001..P100, 100 lock timeouts left all pending, hot=7")

            # A backfill before this pass's cursor is deliberately left for the next pass.
            add(observer, "A000", "late", 2, CUTOFF - timedelta(seconds=1))
            assert scan_page(worker, page.resume, lock_ms=5) == Batch(("P101",), (), (), None)
            assert states(observer)["P101"] == "CLOSED"
            assert states(observer)["A000"] == states(observer)["P102"] == "PENDING"
            assert stock(observer) == {"hot": 7, "cold": 14, "late": 5}
            print("PASS same expiry P101 closed, cold=14, earlier backfill and cutoff+1us pending")

        # One payment is visible before retry. A rejected transaction did not consume the reservation.
        assert observer.execute("UPDATE orders SET status='PAID' WHERE id='P001' AND status='PENDING'").rowcount == 1
        retry = scan_page(worker, start, lock_ms=50)
        assert retry == Batch(("A000", *HOT_IDS[1:]), (), (), Cursor(CUTOFF, (CUTOFF, "P100")))
        assert scan_page(worker, retry.resume) == Batch((), (), (), None)
        assert scan_page(worker, start) == Batch((), (), (), None)
        expected = {name: "CLOSED" for name in HOT_IDS}
        expected.update(P001="PAID", P101="CLOSED", P102="PENDING", A000="CLOSED")
        assert states(observer) == expected
        assert stock(observer) == {"hot": 106, "cold": 14, "late": 7}
        print("PASS rescan: P001 paid, 99 closed, hot=106, A000 closed, late=7, repeat empty")
        assert scan_page(worker, Cursor(LATER)) == Batch(("P102",), (), (), None)
        assert stock(observer)["cold"] == 16
        assert scan_page(worker, Cursor(LATER)) == Batch((), (), (), None)
        print("PASS advancing cutoff by 1us closes only P102, cold=16")
        paid_during_page(blocker, worker, observer)
        shared_increments(blocker, worker, observer)
        with worker.transaction():
            try:
                scan_page(worker, start)
            except ValueError as error:
                assert "autocommit" in str(error)
            else:
                raise AssertionError("outer transaction accepted")
