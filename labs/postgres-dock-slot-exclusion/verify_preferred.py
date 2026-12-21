"""First booking across a driver's ranked list of acceptable docks."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from time import monotonic, sleep

import psycopg
from psycopg import sql
from psycopg.errors import CheckViolation, LockNotAvailable

from bays import assign, maintain, transfer
from preferred import book_first
from verify_commands import race_booking
from verify_transfer import has_receipt, live


A, B, N = "pref-A", "pref-B", "pref-N"
LEFT = ("BOOKED", 1, A, (1, 2))
RIGHT = ("BOOKED", 1, B, (3, 4))
BUSY = ("OCCUPIED", None, None, ())
CONFLICT = ("KEY_CONFLICT", None, None, ())


def at(hour, minute=0):
    return datetime(2026, 12, 21, hour, minute, tzinfo=timezone.utc)


def reserve(db, request, key, hour, order=(B, A)):
    return book_first(db, request, key, order, at(hour), at(hour + 1), width=2)


def check_selection(db):
    for order in ([], "AB", {B, A}, [B, B], [B, ""], [B, "unknown"]):
        try:
            reserve(db, "pref-invalid-list", "pref-unused-truck", 9, order)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid candidates accepted")
        assert not has_receipt(db, "pref-invalid-list") and not live(db, "pref-unused-truck")

    assert reserve(db, "pref-no-pair", "pref-wide-0", 9, [N]) == ("NO_LAYOUT", None, None, ())
    assert book_first(db, "pref-small", "pref-small-1", [N, B], at(9), at(10), width=1) == (
        "BOOKED", 1, N, (1,))
    assert maintain(db, "pref-hold-B", "schedule", "pref-work-B", 0, B, 4, at(10, 30), at(10, 31)) == (
        "BOOKED", 1, (4,))
    assert reserve(db, "pref-first", "pref-wide-1", 10) == LEFT
    assert live(db, "pref-wide-1") == [(A, 1, 2, at(10), at(11), 1)]
    assert reserve(db, "pref-denied", "pref-wide-2", 10, [N, A, B]) == BUSY
    assert not live(db, "pref-wide-2")
    assert maintain(db, "pref-release-B", "cancel", "pref-work-B", 1, B, 4)[0] == "CANCELLED"
    assert reserve(db, "pref-denied", "pref-wide-2", 10, [N, A, B]) == BUSY
    assert transfer(db, "pref-shift", "pref-wide-1", 1, A, B) == ("TRANSFERRED", 2, (3, 4))
    assert live(db, "pref-wide-1") == [(B, 3, 4, at(10), at(11), 2)]
    plus8 = timezone(timedelta(hours=8))
    assert book_first(db, "pref-first", "pref-wide-1", [B, A], at(10).astimezone(plus8),
                      at(11).astimezone(plus8), width=2) == LEFT
    # A damaged success receipt must not silently use the current dock.
    with db.transaction(force_rollback=True):
        db.execute("DELETE FROM fixed.choice WHERE request_id='pref-first'")
        try:
            reserve(db, "pref-first", "pref-wide-1", 10)
        except RuntimeError as exc:
            assert "missing original dock" in str(exc)
        else:
            raise AssertionError("missing choice accepted")
    assert reserve(db, "pref-first", "pref-wide-1", 10, [A, B]) == CONFLICT
    assert book_first(db, "pref-first", "pref-wide-1", [B, A], at(10), at(11), width=1) == CONFLICT
    assert assign(db, "pref-first", "book", "pref-wide-1", 0, B, at(10), at(11), width=2)[0] == "KEY_CONFLICT"
    assert reserve(db, "pref-duplicate-id", "pref-wide-1", 10) == ("ID_USED", None, None, ())
    assert reserve(db, "pref-fresh", "pref-wide-2", 10, [N, A, B]) == LEFT
    print("PASS B closed 1 minute -> A 1+2; moved to B 3+4 v2, replay A v1; reorder refused; busy replay fixed")


def check_failed_choice(db):
    db.execute("ALTER TABLE fixed.choice ADD CONSTRAINT fail_choice CHECK (request_id <> 'pref-fault')")
    try:
        reserve(db, "pref-fault", "pref-truck-fault", 11)
    except CheckViolation as exc:
        assert exc.sqlstate == "23514" and exc.diag.constraint_name == "fail_choice"
    else:
        raise AssertionError("expected choice failure")
    assert not has_receipt(db, "pref-fault") and not live(db, "pref-truck-fault")
    db.execute("ALTER TABLE fixed.choice DROP CONSTRAINT fail_choice")
    assert reserve(db, "pref-fault", "pref-truck-fault", 11) == RIGHT
    print("PASS result write 23514 rolled back booking and receipt; same request chose B")


def check_waits(options, db):
    race = partial(race_booking, options, db, command=reserve, receipts=sql.Identifier("fixed", "receipt"))
    assert race(("pref-driver-1", "pref-truck-1", 12), ("pref-driver-2", "pref-truck-2", 12), RIGHT) == LEFT
    assert reserve(db, "pref-driver-3", "pref-truck-3", 12) == BUSY
    assert not live(db, "pref-truck-3")
    assert race(("pref-aborted", "pref-truck-4", 13), ("pref-waiting", "pref-truck-5", 13), RIGHT, rollback=True) == RIGHT
    assert not has_receipt(db, "pref-aborted") and not live(db, "pref-truck-4")
    cmd = ("pref-retry-1", "pref-truck-6", 14)
    assert race(cmd, cmd, RIGHT) == RIGHT
    assert race(("pref-retry-2", "pref-truck-7", 15), ("pref-retry-2", "pref-truck-7", 15, (A, B)), RIGHT) == CONFLICT
    assert db.execute("""
        SELECT id,dock FROM fixed.reservation
        WHERE id IN ('pref-truck-1','pref-truck-2','pref-truck-4','pref-truck-5','pref-truck-6','pref-truck-7') ORDER BY id
    """).fetchall() == [("pref-truck-1", B), ("pref-truck-2", A), ("pref-truck-5", B), ("pref-truck-6", B), ("pref-truck-7", B)]
    print("PASS 4 waits: B committed -> A, B rolled back -> B, same key -> B once, reordered key -> conflict")


def check_lock_order(options, db):
    request = ("pref-reverse-pref", "pref-truck-8", 16)
    with (psycopg.connect(**options) as leader, psycopg.connect(**options) as waiter,
          ThreadPoolExecutor(max_workers=1) as pool):
        with leader.transaction():
            leader.execute("SELECT 1 FROM fixed.dock WHERE dock=%s FOR NO KEY UPDATE", (A,))
            try:
                with db.transaction():
                    db.execute("SET LOCAL lock_timeout='200ms'")
                    reserve(db, *request)
            except LockNotAvailable as exc:
                assert exc.sqlstate == "55P03"
            else:
                raise AssertionError("expected lock timeout")
            assert not has_receipt(db, request[0]) and not live(db, request[1])
            future = pool.submit(reserve, waiter, *request)
            deadline = monotonic() + 4
            while leader.info.backend_pid not in db.execute(
                    "SELECT pg_blocking_pids(%s)", (waiter.info.backend_pid,)).fetchone()[0]:
                if future.done() or monotonic() >= deadline:
                    raise AssertionError("expected waiter on A")
                sleep(0.02)
            with db.transaction():
                assert db.execute("SELECT 1 FROM fixed.dock WHERE dock=%s FOR NO KEY UPDATE NOWAIT",
                                  (B,)).fetchone() == (1,)
        assert future.result(timeout=8) == RIGHT

        # Even with A available, don't mistake a locked first choice for a full one.
        preferred = ("pref-busy-lock", "pref-truck-9", 19)
        with leader.transaction():
            leader.execute("SELECT 1 FROM fixed.dock WHERE dock=%s FOR NO KEY UPDATE", (B,))
            with db.transaction():
                db.execute("SET LOCAL lock_timeout='200ms'")
                try:
                    reserve(db, *preferred)
                except LockNotAvailable as exc:
                    assert exc.sqlstate == "55P03"
                else:
                    raise AssertionError("skipped locked first choice")
        assert not has_receipt(db, preferred[0]) and not live(db, preferred[1])
        assert reserve(db, *preferred) == RIGHT
    print("PASS 55P03 no receipt; prefers B, waits for A with B lockable, retry booked B")


def verify_preferred(options, db):
    db.execute(Path(__file__).with_name("choice.sql").read_text(encoding="utf-8"))
    db.execute("INSERT INTO fixed.dock VALUES (%s),(%s),(%s)", (A, B, N))
    db.execute("""
        INSERT INTO fixed.layout VALUES
        ('pref-A','[1,2)'),('pref-A','[2,3)'),('pref-A','[1,3)'),
        ('pref-B','[3,4)'),('pref-B','[4,5)'),('pref-B','[3,5)'),
        ('pref-N','[1,2)'),('pref-N','[2,3)')
    """)
    check_selection(db)
    check_failed_choice(db)
    check_waits(options, db)
    check_lock_order(options, db)
    assert db.execute("""
        SELECT count(*) FROM fixed.receipt r LEFT JOIN fixed.choice c USING(request_id)
        WHERE r.payload->>'action'='book_first'
          AND ((r.outcome='BOOKED') IS DISTINCT FROM (c.dock IS NOT NULL))
    """).fetchone() == (0,)
    assert db.execute("""
        SELECT count(*) FROM fixed.reservation a JOIN fixed.reservation b
        ON a.id < b.id AND a.dock=b.dock AND a.slot && b.slot AND a.bays && b.bays
        WHERE NOT a.cancelled AND NOT b.cancelled
    """).fetchone() == (0,)
    print("PASS missing/unexpected choices=0; active bay collisions=0")
