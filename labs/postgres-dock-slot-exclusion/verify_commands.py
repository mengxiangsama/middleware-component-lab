"""Observe real lock waits and check the committed result from a third session."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import partial
from time import monotonic, sleep

import psycopg
from psycopg import sql

from booking import apply


def race_booking(options, observer, first, second, expected, *, rollback=False,
                 command=apply, receipts=sql.Identifier("dock_request")):
    with (psycopg.connect(**options) as leader, psycopg.connect(**options) as waiter,
          ThreadPoolExecutor(max_workers=1) as pool):
        with leader.transaction(force_rollback=rollback):
            assert command(leader, *first) == expected
            waiter_pid = waiter.info.backend_pid
            future = pool.submit(command, waiter, *second)
            deadline = monotonic() + 4
            while True:
                blockers, = observer.execute("SELECT pg_blocking_pids(%s)",
                                             (waiter_pid,)).fetchone()
                if leader.info.backend_pid in blockers:
                    break
                if future.done() or monotonic() >= deadline:
                    raise AssertionError(f"no lock wait for {second[0]}")
                sleep(0.02)
            assert not observer.execute(
                sql.SQL("SELECT 1 FROM {} WHERE request_id IN (%s, %s)").format(receipts),
                (first[0], second[0]),
            ).fetchall()
        return future.result(timeout=8)


def verify_commands(options, observer):
    def at(hour, minute=0):
        return datetime(2026, 12, 17, hour, minute, tzinfo=timezone.utc)

    def state(booking_id):
        return observer.execute("""
            SELECT revision, cancelled, lower(slot), upper(slot)
            FROM dock_slot WHERE id=%s
        """, (booking_id,)).fetchone()

    def receipt(key):
        return observer.execute("""
            SELECT outcome, applied_revision FROM dock_request WHERE request_id=%s
        """, (key,)).fetchone()

    race = partial(race_booking, options, observer)

    dock = "east-2"
    booked = ("BOOKED", 1)
    busy = ("OCCUPIED", None)
    stale = ("STALE", None)
    a = ("a1", "book", "A", 0, dock, at(10), at(11))
    b = ("b1", "book", "B", 0, dock, at(10, 30), at(11, 30))
    assert race(a, b, booked) == busy
    assert state("A") == (1, False, at(10), at(11)) and state("B") is None
    assert receipt("b1") == busy
    print("PASS overlap waited for commit: A booked, B occupied")

    c = ("c1", "book", "C", 0, dock, at(11), at(12))
    d = ("d1", "book", "D", 0, dock, at(11, 30), at(12, 30))
    assert race(c, d, booked, rollback=True) == booked
    assert state("C") is None and receipt("c1") is None
    assert state("D") == (1, False, at(11, 30), at(12, 30))
    assert apply(observer, *c) == busy
    print("PASS overlap waited for rollback: C and its receipt absent, D booked")

    assert apply(observer, "move-busy", "move", "A", 1, dock, at(12), at(13)) == busy
    assert state("A") == (1, False, at(10), at(11))
    assert apply(observer, "check-old", "book", "E", 0, dock, at(10), at(11)) == busy
    print("PASS failed move retained A 10:00-11:00 revision=1")

    move = ("move-ok", "move", "A", 1, dock, at(13), at(14))
    assert race(move, ("cancel-old", "cancel", "A", 1), ("MOVED", 2)) == stale
    assert state("A") == (2, False, at(13), at(14))
    assert apply(observer, *b) == busy  # Same request returns the earlier rejection.
    assert apply(observer, "b2", *b[1:]) == booked
    assert state("B") == (1, False, at(10, 30), at(11, 30))
    print("PASS move won: stale cancel rejected, old B request occupied, new request booked")

    cancel = ("cancel-new", "cancel", "A", 2)
    reuse = ("f1", "book", "F", 0, dock, at(13), at(14))
    assert race(cancel, ("f0", *reuse[1:]), ("CANCELLED", 3), rollback=True) == busy
    assert receipt("cancel-new") is None and state("A") == (2, False, at(13), at(14))
    assert state("F") is None
    print("PASS cancellation rollback kept A active, waiting F rejected")
    assert race(cancel, reuse, ("CANCELLED", 3)) == booked
    assert state("F") == (1, False, at(13), at(14))
    assert apply(observer, *a) == booked
    assert apply(observer, *move) == ("MOVED", 2)
    assert apply(observer, *cancel) == ("CANCELLED", 3)
    assert apply(observer, "a1", "book", "A", 0, dock, at(8), at(9)) == ("KEY_CONFLICT", None)
    assert apply(observer, "a2", "book", "A", 0, dock, at(8), at(9)) == ("ID_USED", None)
    assert state("A") == (3, True, at(13), at(14))
    print("PASS cancellation released slot to F, historical retries did not revive A")

    g = ("g1", "book", "G", 0, dock, at(15), at(16))
    assert race(g, g, booked) == booked
    assert receipt("g1") == booked
    assert apply(observer, "g1", "book", "G", 0, dock,
                 datetime.fromisoformat("2026-12-17T23:00:00+08:00"),
                 datetime.fromisoformat("2026-12-18T00:00:00+08:00")) == booked
    assert race(("g2", "cancel", "G", 1), ("g3", "move", "G", 1, dock, at(16), at(17)),
                ("CANCELLED", 2)) == stale
    assert state("G") == (2, True, at(15), at(16))
    assert observer.execute("""
        SELECT id FROM dock_slot WHERE dock=%s AND NOT cancelled ORDER BY id
    """, (dock,)).fetchall() == [("B",), ("D",), ("F",)]
    assert not observer.execute("SELECT 1 FROM dock_request WHERE outcome IS NULL").fetchall()
    for left, right in [(at(17), at(17)), (at(18), at(17)), (at(17).replace(tzinfo=None), at(18))]:
        try:
            apply(observer, "invalid", "book", "H", 0, dock, left, right)
        except ValueError:
            pass
        else:
            raise AssertionError("expected an invalid interval")
    assert receipt("invalid") is None and state("H") is None
    print("PASS same-key race and equivalent offsets replayed once, cancel won, active=B,D,F")
