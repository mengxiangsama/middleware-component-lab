"""Keep a truck's full interval across docks. Observe lock waits in independent sessions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import partial
from time import monotonic, sleep

import psycopg
from psycopg import sql
from psycopg.errors import LockNotAvailable

from bays import assign, maintain, transfer
from verify_bays import FIRST, SECOND, FULL, STALE
from verify_commands import race_booking


A, B, C, N = "dock-A", "dock-B", "dock-C", "singles"
MOVED = ("TRANSFERRED", 2, (3, 4))
CONFLICT = ("KEY_CONFLICT", None, ())


def at(hour, minute=0):
    return datetime(2026, 12, 20, hour, minute, tzinfo=timezone.utc)


def live(db, key):
    return db.execute("""
        SELECT dock,lower(bays),upper(bays)-1,lower(slot),upper(slot),revision
        FROM fixed.reservation WHERE id=%s AND kind='truck' AND NOT cancelled
    """, (key,)).fetchall()


def has_receipt(db, key):
    return db.execute("SELECT 1 FROM fixed.receipt WHERE request_id=%s", (key,)).fetchone()


def book(db, request, key, dock, hour):
    return assign(db, request, "book", key, 0, dock, at(hour), at(hour+1), width=2)


def check_transfer(db):
    assert book(db, "reserve-X", "X", A, 10) == FIRST
    original = [(A, 1, 2, at(10), at(11), 1)]
    assert live(db, "X") == original
    assert maintain(db, "shut-4", "schedule", "repair-4", 0, B, 4, at(10, 30), at(10, 31)) == (
        "BOOKED", 1, (4,))

    # Negative control: cancel followed by a refused replacement leaves no live reservation.
    with db.transaction(force_rollback=True):
        assert assign(db, "drop", "cancel", "X", 1, A)[0] == "CANCELLED"
        assert book(db, "replace", "replacement", B, 10) == FULL
        assert not live(db, "X") and not live(db, "replacement")
    assert live(db, "X") == original
    assert transfer(db, "not-work", "repair-4", 1, B, A) == STALE
    assert transfer(db, "not-approved", "X", 1, A, N) == ("NO_LAYOUT", None, ())
    refused = ("try-X", "X", 1, A, B)
    assert transfer(db, *refused) == FULL and live(db, "X") == original
    assert maintain(db, "reopen", "cancel", "repair-4", 1, B, 4)[0] == "CANCELLED"
    assert transfer(db, *refused) == FULL and live(db, "X") == original

    move = ("send-X", "X", 1, A, B)
    assert transfer(db, *move) == MOVED
    assert live(db, "X") == [(B, 3, 4, at(10), at(11), 2)]
    assert assign(db, "late-X", "cancel", "X", 1, A) == STALE
    assert assign(db, "old-site", "cancel", "X", 2, A) == STALE
    assert transfer(db, "send-X", "X", 1, A, C) == CONFLICT
    assert transfer(db, "send-X", "X", 1, C, B) == CONFLICT
    assert assign(db, "send-X", "cancel", "X", 2, B) == CONFLICT
    assert book(db, "reuse-A", "next-A", A, 10) == FIRST
    assert transfer(db, "back", "X", 2, B, A) == FULL
    assert transfer(db, "send-C", "X", 2, B, C) == ("TRANSFERRED", 3, (1, 2))
    assert transfer(db, *move) == MOVED
    assert live(db, "X") == [(C, 1, 2, at(10), at(11), 3)]
    assert assign(db, "finish-X", "cancel", "X", 3, C)[0] == "CANCELLED"
    assert transfer(db, "after-cancel", "X", 4, C, B) == STALE
    assert not live(db, "X")

    assert assign(db, "reserve-van", "book", "van", 0, A, at(10), at(11), width=1) == FULL
    assert assign(db, "single", "book", "van", 0, B, at(10), at(11), width=1)[0] == "BOOKED"
    assert transfer(db, "van-to-N", "van", 1, B, N) == ("TRANSFERRED", 2, (1,))
    for revision, source, target in [(True, A, B), (0, A, B), (1, A, A), (1, A, "unknown")]:
        try:
            transfer(db, "invalid-transfer", "X", revision, source, target)
        except ValueError:
            assert not has_receipt(db, "invalid-transfer")
        else:
            raise AssertionError("invalid transfer accepted")
    print("PASS cancel first: no live truck (rolled back); 1 min closure: OCCUPIED, kept A 1+2 v1")
    print("PASS old refusal stable; new request B 3+4 v2; replay B v2 while current C v3")


def dispatch(db, key, command, *args):
    return command(db, key, *args)


def check_races(options, db):
    race = partial(race_booking, options, db, command=dispatch, receipts=sql.Identifier("fixed", "receipt"))
    for hour, undo in [(11, False), (12, True)]:
        key = f"car-{hour}"
        assert book(db, "book-" + key, key, A, hour) == FIRST
        move = ("move-" + key, transfer, key, 1, A, B)
        incoming = ("fill-" + key, book, "new-" + key, A, hour)
        result = race(move, incoming, MOVED, rollback=undo)
        if undo:
            assert result == FULL and not has_receipt(db, move[0])
            assert live(db, key) == [(A, 1, 2, at(hour), at(hour+1), 1)]
            assert dispatch(db, *move) == MOVED
        else:
            assert result == FIRST
            assert live(db, "new-" + key) == [(A, 1, 2, at(hour), at(hour+1), 1)]
        assert live(db, key) == [(B, 3, 4, at(hour), at(hour+1), 2)]

    assert book(db, "start-Y", "Y", A, 13) == FIRST
    repair = ("block-Y", maintain, "schedule", "repair-Y", 0, B, 3, at(13, 15), at(13, 16))
    attempt = ("try-Y", transfer, "Y", 1, A, B)
    assert race(repair, attempt, ("BOOKED", 1, (3,))) == FULL
    assert live(db, "Y") == [(A, 1, 2, at(13), at(14), 1)]

    assert book(db, "start-Z", "Z", A, 14) == FIRST
    first = ("to-B", transfer, "Z", 1, A, B)
    other = ("to-C", transfer, "Z", 1, A, C)
    assert race(first, other, MOVED) == STALE
    assert live(db, "Z") == [(B, 3, 4, at(14), at(15), 2)]
    assert book(db, "start-R", "R", A, 15) == FIRST
    retry = ("same-send", transfer, "R", 1, A, B)
    assert race(retry, retry, MOVED) == MOVED
    assert live(db, "R") == [(B, 3, 4, at(15), at(16), 2)]
    print("PASS 5 waits: source reuse BOOKED/rollback OCCUPIED, repair OCCUPIED, rival STALE, retry v2")


def check_reverse(options, db):
    assert book(db, "start-Q", "Q", B, 16) == SECOND
    reverse = ("reverse-Q", "Q", 1, B, A)
    with (psycopg.connect(**options) as leader, psycopg.connect(**options) as mover,
          ThreadPoolExecutor(max_workers=1) as pool):
        with leader.transaction():
            leader.execute("SELECT 1 FROM fixed.dock WHERE dock=%s FOR NO KEY UPDATE", (A,))
            try:
                with db.transaction():
                    db.execute("SET LOCAL lock_timeout='200ms'")
                    transfer(db, *reverse)
            except LockNotAvailable as exc:
                assert exc.sqlstate == "55P03"
            else:
                raise AssertionError("expected lock timeout")
            assert not has_receipt(db, reverse[0])
            assert live(db, "Q") == [(B, 3, 4, at(16), at(17), 1)]

            future = pool.submit(transfer, mover, *reverse)
            until = monotonic() + 4
            while leader.info.backend_pid not in db.execute(
                "SELECT pg_blocking_pids(%s)", (mover.info.backend_pid,)).fetchone()[0]:
                if future.done() or monotonic() > until:
                    raise AssertionError("reverse transfer did not wait for A")
                sleep(0.02)
            # Even though the source is B, the reverse request must not hold B while waiting on A.
            with db.transaction():
                assert db.execute("SELECT 1 FROM fixed.dock WHERE dock=%s FOR NO KEY UPDATE NOWAIT",
                                  (B,)).fetchone() == (1,)
        assert future.result(timeout=8) == ("TRANSFERRED", 2, (1, 2))
    assert live(db, "Q") == [(A, 1, 2, at(16), at(17), 2)]
    assert transfer(db, "Q-back", "Q", 2, A, B) == ("TRANSFERRED", 3, (3, 4))
    assert transfer(db, "obsolete-Q", "Q", 1, B, A) == STALE
    assert assign(db, "obsolete-cancel", "cancel", "Q", 1, B) == STALE
    assert live(db, "Q") == [(B, 3, 4, at(16), at(17), 3)]
    print("PASS B->A: 55P03 no receipt; same key waited on A with B lockable, then A 1+2 v2; back at B v3 rejected v1")


def verify_transfer(options, db):
    db.execute("INSERT INTO fixed.dock SELECT unnest(%s::text[])", ([A, B, C, N],))
    db.execute("""
        INSERT INTO fixed.layout
        SELECT dock, span::int4range FROM fixed.dock
        CROSS JOIN (VALUES ('[1,2)'),('[2,3)'),('[1,3)')) x(span)
        WHERE dock=ANY(%s) AND (dock<>%s OR span<>'[1,3)')
    """, ([A, C, N], N))
    db.execute("INSERT INTO fixed.layout VALUES (%s,'[3,4)'),(%s,'[4,5)'),(%s,'[3,5)')", (B, B, B))
    check_transfer(db)
    check_races(options, db)
    check_reverse(options, db)
    assert db.execute("""
        SELECT count(*) FROM fixed.reservation a JOIN fixed.reservation b
        ON a.id < b.id AND a.dock=b.dock AND a.slot && b.slot AND a.bays && b.bays
        WHERE NOT a.cancelled AND NOT b.cancelled
    """).fetchone() == (0,)
    print("PASS active bay collisions after transfers=0")
