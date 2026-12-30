"""Real PostgreSQL commit, rollback and lock waits for a single-bay waitlist."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from functools import partial
from itertools import permutations
from pathlib import Path
from time import monotonic, sleep

import psycopg
from psycopg import sql
from psycopg.errors import CheckViolation, ExclusionViolation, LockNotAvailable

from verify_commands import race_booking
from waitlist import apply_waitlist, mark_seen


def verify_waitlist(options, db):
    db.execute(Path(__file__).with_name("waitlist.sql").read_text(encoding="utf-8"))
    db.execute("""INSERT INTO standby.dock VALUES
                  ('east'), ('west'), ('order'), ('withdraw'), ('promote'), ('fault'), ('cutoff')""")
    start = (db.execute("SELECT clock_timestamp()").fetchone()[0] + timedelta(days=2)).replace(
        hour=10, minute=0, second=0, microsecond=0)

    def join(key, dock="east", first=0, last=120):
        return ("join-" + key, "join", key, 0, dock,
                start + timedelta(minutes=first), start + timedelta(minutes=last))

    def cancel(key, dock="east", version=1):
        return ("cancel-" + key, "cancel", key, version, dock)

    def state(key):
        return db.execute("SELECT state, revision FROM standby.reservation WHERE id=%s",
                          (key,)).fetchone()

    def active(dock):
        return db.execute("""SELECT id, revision FROM standby.reservation
                             WHERE dock=%s AND state='BOOKED' ORDER BY id""", (dock,)).fetchall()

    def receipt(key):
        return db.execute("SELECT outcome, applied_revision FROM standby.dock_request WHERE request_id=%s",
                          (key,)).fetchone()

    apply = partial(apply_waitlist, db)
    race = partial(race_booking, options, db, command=apply_waitlist,
                   receipts=sql.Identifier("standby", "dock_request"))
    booked, queued, promoted = ("BOOKED", 1), ("WAITING", 1), ("BOOKED", 2)
    released, stale = ("CANCELLED", 2), ("STALE", None)

    # The oldest truck still conflicts with R for 30 minutes. B and D can share the gap.
    assert apply(*join("A")) == booked
    assert apply(*join("R", first=120, last=180)) == booked
    assert apply(*join("long", first=90, last=150)) == queued
    b = join("B", last=60)
    assert race(b, b, queued) == queued
    assert apply(*join("C", last=60)) == queued
    assert apply(*join("D", first=60)) == queued
    assert apply(*join("W", "west")) == booked
    assert apply("other-dock", *join("B", "west")[1:]) == ("ID_USED", None)
    assert apply("join-B", *join("B", last=61)[1:]) == ("KEY_CONFLICT", None)

    assert race(cancel("A"), join("late"), released, rollback=True) == queued
    assert receipt("cancel-A") is None and active("east") == [("A", 1), ("R", 1)]
    assert state("B") == state("D") == queued
    assert db.execute("SELECT * FROM standby.promotion_notice").fetchall() == []
    assert race(cancel("A"), join("new"), released) == queued
    assert active("east") == [("B", 2), ("D", 2), ("R", 1)]
    assert all(state(key) == queued for key in ("C", "long", "late", "new"))
    assert active("west") == [("W", 1)]
    assert apply(*b[:5], *(t.astimezone(timezone(timedelta(hours=8))) for t in b[5:])) == queued
    assert state("B") == promoted and receipt("join-B") == queued
    check_b = """
        SELECT q.outcome, q.applied_revision, b.state, b.revision
        FROM standby.dock_request q
        JOIN standby.reservation b ON b.id = (q.payload->>'booking')
        WHERE q.request_id = 'join-B';
    """
    assert db.execute(check_b).fetchone() == ("WAITING", 1, "BOOKED", 2)
    assert apply("leave-B", "withdraw", "B", 1, "east") == stale
    assert apply("cancel-old", "cancel", "B", 1, "east") == stale
    assert apply(*cancel("A")) == released
    unread = "SELECT booking, revision FROM standby.unread_promotion WHERE dock='east' ORDER BY booking"
    with psycopg.connect(**options) as phone:
        assert phone.execute(unread).fetchall() == [("B", 2), ("D", 2)]
    # Lost response before acknowledgement: both notices survive reconnect.
    with psycopg.connect(**options) as phone:
        assert phone.execute(unread).fetchall() == [("B", 2), ("D", 2)]
        assert not mark_seen(phone, "west", "D", 2)
        assert not mark_seen(phone, "east", "D", 1)
        assert mark_seen(phone, "east", "D", 2)
        assert not mark_seen(phone, "east", "D", 2)
        assert phone.execute(unread).fetchall() == [("B", 2)]
    assert apply(*cancel("B", version=2)) == ("CANCELLED", 3)
    assert db.execute(unread).fetchall() == [("C", 2)]
    assert not mark_seen(db, "east", "B", 2)
    assert db.execute("SELECT booking, seen_at IS NOT NULL FROM standby.promotion_notice "
                      "ORDER BY booking").fetchall() == [("B", False), ("C", False), ("D", True)]
    print("PASS inbox: reconnect B+D, D seen once, cancelled B hidden, only C unread")
    assert state("C") == promoted and state("long") == queued
    assert db.execute(check_b).fetchone() == ("WAITING", 1, "CANCELLED", 3)
    assert apply(*cancel("R")) == released and state("long") == queued
    assert apply(*cancel("D", version=2)) == ("CANCELLED", 3)
    assert state("long") == promoted and state("late") == queued
    print("PASS waitlist: rollback kept A; commit booked B+D before newcomer; C then long promoted")
    print("PASS join-B replay WAITING v1, current BOOKED v2; cancelled v3; other dock independent")

    # Both directions of a race between withdrawing from the queue and releasing the bay.
    for dock in ("withdraw", "promote"):
        root, first, next_id = [dock + suffix for suffix in ("-owner", "-first", "-next")]
        assert apply(*join(root, dock)) == booked
        assert apply(*join(first, dock)) == apply(*join(next_id, dock)) == queued
        leave = ("leave-" + first, "withdraw", first, 1, dock)
        if dock == "withdraw":
            assert race(leave, cancel(root, dock), ("WITHDRAWN", 2)) == released
            assert state(first) == ("WITHDRAWN", 2) and state(next_id) == promoted
        else:
            assert race(cancel(root, dock), leave, released) == stale
            assert state(first) == promoted and state(next_id) == queued
            assert apply("leave-current", "withdraw", first, 2, dock) == stale
            assert apply(leave[0], "cancel", first, 1, dock) == ("KEY_CONFLICT", None)
    print("PASS withdrawal first -> next booked; promotion first -> withdrawal STALE, booking retained")

    assert apply(*join("X", "fault")) == booked
    assert apply(*join("Y", "fault")) == queued
    release = cancel("X", "fault")
    with psycopg.connect(**options) as blocker:
        with blocker.transaction(), db.transaction():
            blocker.execute("SELECT id FROM standby.dock WHERE id='fault' FOR UPDATE")
            db.execute("SET LOCAL lock_timeout='120ms'")
            try:
                apply(*release)
            except LockNotAvailable as exc:
                assert exc.sqlstate == "55P03"
            else:
                raise AssertionError("release bypassed dock lock")
    assert receipt(release[0]) is None and state("X") == booked and state("Y") == queued
    db.execute("""ALTER TABLE standby.dock_request ADD CONSTRAINT reject_receipt
                  CHECK (request_id <> 'cancel-X' OR outcome IS NULL)""")
    try:
        apply(*release)
    except CheckViolation as exc:
        assert exc.diag.constraint_name == "reject_receipt"
    else:
        raise AssertionError("receipt write must fail after promotion")
    assert receipt(release[0]) is None and state("X") == booked and state("Y") == queued
    db.execute("ALTER TABLE standby.dock_request DROP CONSTRAINT reject_receipt")
    assert db.execute("SELECT * FROM standby.promotion_notice WHERE booking='Y'").fetchall() == []
    db.execute("ALTER TABLE standby.promotion_notice ADD CONSTRAINT reject_y CHECK (booking <> 'Y')")
    try:
        apply(*release)
    except CheckViolation as exc:
        assert exc.diag.constraint_name == "reject_y"
    else:
        raise AssertionError("notice failure must roll back cancellation")
    assert receipt(release[0]) is None and state("X") == booked and state("Y") == queued
    db.execute("ALTER TABLE standby.promotion_notice DROP CONSTRAINT reject_y")
    assert race(release, release, released) == released
    assert state("Y") == promoted and receipt(release[0]) == released
    assert db.execute("SELECT revision FROM standby.promotion_notice WHERE booking='Y'").fetchall() == [(2,)]
    print("PASS notice failure: X retained, Y waiting, concurrent retry created one Y v2 notice")
    print("PASS 55P03 and receipt 23514: X retained, Y waiting, no receipt; same key twice -> Y v2")

    # All 24 arrival orders: the first full-length or middle request excludes both
    # short ones. If a short request comes first, both adjacent shorts can book.
    windows = {"left": (0, 60), "right": (60, 120), "middle": (30, 90), "full": (0, 120)}
    for order in permutations(windows):
        with db.transaction(force_rollback=True):
            assert apply(*join("owner", "order")) == booked
            for key in order:
                assert apply(*join(key, "order", *windows[key])) == queued
            assert apply(*cancel("owner", "order")) == released
            winners = {"left", "right"} if order[0] in ("left", "right") else {order[0]}
            assert active("order") == sorted((key, 2) for key in winners), order
            assert all(state(key) == queued for key in windows.keys() - winners)
    print("PASS 24 queue orders: first full or middle -> 1 truck; first short -> 2 adjacent trucks")

    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        try:
            apply(*join("wrong-isolation"))
        except ValueError as exc:
            assert str(exc) == "use READ COMMITTED"
        else:
            raise AssertionError("wrong isolation accepted")
    assert receipt("join-wrong-isolation") is None and state("wrong-isolation") is None

    # Wait across a real database-clock boundary, not just a pre-expired fixture.
    assert apply(*join("parent", "cutoff")) == booked
    with (psycopg.connect(**options) as waiter, psycopg.connect(**options) as blocker,
          ThreadPoolExecutor(max_workers=1) as pool):
        with blocker.transaction():
            due, = db.execute("SELECT clock_timestamp() + interval '2 seconds'").fetchone()
            assert apply("exp", "join", "early", 0, "cutoff", due, start + timedelta(hours=1)) == queued
            assert apply(*join("later", "cutoff")) == queued
            blocker.execute("SELECT id FROM standby.dock WHERE id='cutoff' FOR UPDATE")
            future = pool.submit(apply_waitlist, waiter, *cancel("parent", "cutoff"))
            deadline = monotonic() + 4
            while True:
                pids, clock = db.execute("SELECT pg_blocking_pids(%s), clock_timestamp()",
                                         (waiter.info.backend_pid,)).fetchone()
                if blocker.info.backend_pid in pids:
                    assert clock < due
                    break
                if future.done() or monotonic() > deadline:
                    raise AssertionError("no cancellation lock wait")
                sleep(0.01)
            db.execute("SELECT pg_sleep(GREATEST(0, extract(epoch FROM (%s - clock_timestamp()))))",
                       (due,))
        assert future.result(timeout=8) == released
    assert state("early") == ("EXPIRED", 2) and state("later") == promoted
    assert apply("too-late", "join", "past", 0, "cutoff", due, start) == ("TOO_LATE", None)
    assert state("past") is None
    print("PASS cancellation waited across start: early EXPIRED, later BOOKED; past join TOO_LATE")

    try:
        db.execute("""INSERT INTO standby.reservation(id,dock,slot,state)
                      SELECT 'illegal',dock,slot,'BOOKED' FROM standby.reservation WHERE id='Y'""")
    except ExclusionViolation as exc:
        assert exc.diag.constraint_name == "standby_no_overlap"
    else:
        raise AssertionError("accepted a direct overlapping write")
    assert db.execute("""
        SELECT count(*) FROM standby.reservation a JOIN standby.reservation b
        ON a.dock=b.dock AND a.slot && b.slot AND a.id<b.id
        WHERE a.state='BOOKED' AND b.state='BOOKED'
    """).fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM standby.dock_request WHERE outcome IS NULL").fetchone() == (0,)
    print("PASS standby_no_overlap=23P01; active overlaps=0; incomplete receipts=0")
