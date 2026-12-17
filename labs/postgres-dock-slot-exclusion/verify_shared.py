"""Shared dock capacity: independent peak checks and observed lock waits."""
from datetime import datetime, timedelta, timezone
from functools import partial
from itertools import combinations
from pathlib import Path

import psycopg
from psycopg.errors import (
    CheckViolation, FeatureNotSupported, InvalidTransactionState, LockNotAvailable,
)

from booking import apply
from verify_commands import race_booking

BOOKED = ("BOOKED", 1)
FULL = ("OCCUPIED", None)


def at(hour, minute=0):
    return datetime(2026, 12, 17, hour, minute, tzinfo=timezone.utc)


def unsafe_control(options, observer):
    # Two writers check the same last place before either commits.
    observer.execute("CREATE TABLE unguarded (id text PRIMARY KEY, slot tstzrange NOT NULL)")
    insert = "INSERT INTO unguarded VALUES (%s, tstzrange(%s, %s, '[)'))"
    observer.execute(insert, ("base", at(8), at(9)))
    with psycopg.connect(**options) as left, psycopg.connect(**options) as right:
        with left.transaction(), right.transaction():
            for db in (left, right):
                assert db.execute("SELECT count(*) FROM unguarded WHERE slot @> %s",
                                  (at(8),)).fetchone() == (1,)
            left.execute(insert, ("one", at(8), at(9)))
            right.execute(insert, ("two", at(8), at(9)))
    assert observer.execute("SELECT count(*) FROM unguarded WHERE slot @> %s", (at(8),)).fetchone() == (3,)
    observer.execute("DROP TABLE unguarded")
    print("PASS unguarded: both saw 1/2, committed 3/2")


def verify_windows(conn):
    slots = [(at(10), at(11)), (at(11), at(12)), (at(10, 30), at(11, 30))]
    for key, (start, end) in zip("ABC", slots):
        assert apply(conn, "new-" + key, "book", key, 0, "east", start, end) == BOOKED
    # C touched two different occupants but never made the peak exceed two.
    assert conn.execute("""
        SELECT count(*) FROM dock_slot WHERE dock='east' AND id <> 'C'
          AND slot && (SELECT slot FROM dock_slot WHERE id='C')
    """).fetchone() == (2,)
    assert apply(conn, "middle", "book", "D", 0, "east", at(10, 15), at(11, 45)) == FULL
    print("PASS east: A then B, C spans handoff; two overlaps accepted, middle-only overload rejected")

    # Independent oracle, exact for these quarter-hour endpoints. Undo every probe.
    ticks = [at(9, 30) + timedelta(minutes=15 * i) for i in range(13)]
    accepted = refused = 0
    for start, end in combinations(ticks, 2):
        available = all(sum(lo <= t < hi for lo, hi in slots) < 2 for t in ticks if start <= t < end)
        with conn.transaction(force_rollback=True):
            result = apply(conn, "probe", "book", "probe", 0, "east", start, end)
            assert result == (BOOKED if available else FULL), (start, end, result)
        accepted += int(available)
        refused += int(not available)
    assert not conn.execute("SELECT 1 FROM dock_request WHERE request_id='probe'").fetchall()
    print(f"PASS independent oracle: {accepted} accepted + {refused} rejected, all probes rolled back")


def verify_shared(base, admin):
    admin.execute(Path(__file__).with_name("shared.sql").read_text(encoding="utf-8"))
    options = dict(base, options=base["options"] + " -c search_path=shared")
    with psycopg.connect(**options) as conn:
        assert conn.execute("SELECT current_schema()").fetchone() == ("shared",)
        unsafe_control(options, conn)
        conn.execute("INSERT INTO dock_capacity VALUES ('east',2), ('west',1), ('south',3)")
        verify_windows(conn)
        race = partial(race_booking, options, conn)

        def state(key):
            return conn.execute("""
                SELECT dock, revision, cancelled, lower(slot), upper(slot) FROM dock_slot WHERE id=%s
            """, (key,)).fetchone()

        def receipt(key):
            return conn.execute("SELECT outcome, applied_revision FROM dock_request WHERE request_id=%s",
                                (key,)).fetchone()

        # Move across docks. A failed attempt must leave the original dock occupied.
        assert apply(conn, "x1", "book", "X", 0, "west", at(10), at(12)) == BOOKED
        move = ("x2", "move", "X", 1, "east", at(10, 30), at(11, 30))
        cancel = ("free-c", "cancel", "C", 1)
        assert race(cancel, move, ("CANCELLED", 2), rollback=True) == FULL
        assert state("X") == ("west", 1, False, at(10), at(12))
        assert state("C")[1:3] == (1, False) and receipt("free-c") is None
        assert apply(conn, "west-full", "book", "Y", 0, "west", at(11), at(12)) == FULL
        retry = ("x3", *move[1:])
        assert race(cancel, retry, ("CANCELLED", 2)) == ("MOVED", 2)
        assert apply(conn, *move) == FULL and apply(conn, *retry) == ("MOVED", 2)
        assert apply(conn, "x3", "cancel", "X", 2) == ("KEY_CONFLICT", None)
        assert apply(conn, "late", "cancel", "X", 1) == ("STALE", None)
        assert apply(conn, "x4", "move", "X", 2, "east", at(10, 35), at(11, 25)) == ("MOVED", 3)
        assert state("X") == ("east", 3, False, at(10, 35), at(11, 25))
        assert apply(conn, "y1", "book", "Y", 0, "west", at(11), at(12)) == BOOKED
        print("PASS cancel rollback: X retained west; commit: X moved east, stale cancel refused, west reused")

        def south(key):
            return ("new-" + key, "book", key, 0, "south", at(13), at(14))

        for key in ("P", "Q"):
            assert apply(conn, *south(key)) == BOOKED
        assert race(south("R"), south("S"), BOOKED) == FULL
        assert state("S") is None and receipt("new-S") == FULL
        assert apply(conn, "duplicate-id", *south("R")[1:]) == ("ID_USED", None)
        assert apply(conn, "free-r", "cancel", "R", 1) == ("CANCELLED", 2)
        assert apply(conn, *south("S")) == FULL  # earlier refusal is final for this key
        assert race(south("U"), south("V"), BOOKED, rollback=True) == BOOKED
        assert state("U") is None and receipt("new-U") is None
        print("PASS last of 3: R committed, S refused; after R cancelled, U rolled back, V booked")

        # Bypass the Python writer. The database must still refuse a fourth van.
        try:
            conn.execute("INSERT INTO dock_slot (id,dock,slot) VALUES ('extra','south',tstzrange(%s,%s))",
                         (at(13, 59), at(14, 1)))
        except CheckViolation as error:
            assert error.diag.constraint_name == "dock_capacity_peak"
        else:
            raise AssertionError("overbooked by direct SQL")
        try:
            conn.execute("UPDATE dock_capacity SET places=2 WHERE dock='south'")
        except FeatureNotSupported:
            pass
        else:
            raise AssertionError("changed fixed capacity")
        try:
            with conn.transaction():
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                apply(conn, "wrong-iso", "book", "Z", 0, "west", at(16), at(17))
        except InvalidTransactionState:
            assert receipt("wrong-iso") is None and state("Z") is None
        else:
            raise AssertionError("old snapshot isolation allowed")
        # A different check failure must propagate and roll back the request too.
        try:
            with conn.transaction():
                conn.execute("ALTER TABLE dock_slot ADD CONSTRAINT other_rule CHECK (id <> 'bad')")
                apply(conn, "invalid", "book", "bad", 0, "west", at(16), at(17))
        except CheckViolation as error:
            assert error.diag.constraint_name == "other_rule"
            assert receipt("invalid") is None and state("bad") is None
        else:
            raise AssertionError("unrelated check translated to capacity error")
        print("PASS direct overflow=23514/dock_capacity_peak; resize and repeatable read blocked")
        print("PASS unrelated check propagated without receipt")

        request = ("timeout", "book", "Z", 0, "west", at(16), at(17))
        with psycopg.connect(**options) as blocker, blocker.transaction():
            blocker.execute("SELECT 1 FROM dock_capacity WHERE dock='west' FOR NO KEY UPDATE")
            try:
                with conn.transaction():
                    conn.execute("SET LOCAL lock_timeout='200ms'")
                    apply(conn, *request)
            except LockNotAvailable as error:
                assert error.sqlstate == "55P03"
            else:
                raise AssertionError("missing timeout")
            assert receipt("timeout") is None and state("Z") is None
        assert race(request, request, BOOKED) == BOOKED
        assert receipt("timeout") == BOOKED and state("Z")[1] == 1
        assert not conn.execute("SELECT 1 FROM dock_request WHERE outcome IS NULL").fetchall()
        print("PASS timeout 55P03 left no Z or receipt; two retries returned one booking")

        peaks = conn.execute("""
            WITH starts AS (
              SELECT DISTINCT dock, lower(slot) AS t FROM dock_slot WHERE NOT cancelled
            ), counts AS (
              SELECT s.dock, s.t, count(*) AS used FROM starts s JOIN dock_slot b
                ON b.dock=s.dock AND NOT b.cancelled AND b.slot @> s.t
              GROUP BY s.dock, s.t
            )
            SELECT dock, max(used) FROM counts GROUP BY dock ORDER BY dock
        """).fetchall()
        assert peaks == [("east", 2), ("south", 3), ("west", 1)]
        assert conn.execute("SELECT id FROM dock_slot WHERE NOT cancelled ORDER BY id").fetchall() == [
            (key,) for key in "ABPQVXYZ"
        ]
        assert admin.execute("""
            SELECT id FROM public.dock_slot WHERE dock='east-2' AND NOT cancelled ORDER BY id
        """).fetchall() == [("B",), ("D",), ("F",)]
        print("PASS independent peak audit east=2 south=3 west=1 active=A,B,P,Q,V,X,Y,Z")
