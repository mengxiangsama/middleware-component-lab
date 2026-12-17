"""Verify continuous physical positions, including two numbered bays separated by an aisle."""
from datetime import datetime, timedelta, timezone
from functools import partial
from itertools import product
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.errors import ExclusionViolation, ForeignKeyViolation, LockNotAvailable

from bays import assign
from verify_commands import race_booking


def at(hour, minute=0):
    return datetime(2026, 12, 18, hour, minute, tzinfo=timezone.utc)


FIRST = ("BOOKED", 1, (1, 2))
SECOND = ("BOOKED", 1, (3, 4))
FULL = ("OCCUPIED", None, ())
STALE = ("STALE", None, ())
SEED = """INSERT INTO fixed.reservation(id,dock,bays,slot)
          VALUES (%s,%s,%s,tstzrange(%s,%s,'[)'))"""


def verify_layout(db):
    db.execute("INSERT INTO fixed.dock VALUES ('narrow')")
    db.execute("INSERT INTO fixed.layout VALUES ('narrow','[1,2)'),('narrow','[2,3)')")
    narrow = ("narrow", "book", "narrow", 0, "narrow", at(10), at(11))
    assert assign(db, *narrow, width=2) == assign(db, *narrow, width=2) == ("NO_LAYOUT", None, ())
    assert not db.execute("SELECT 1 FROM fixed.reservation WHERE dock='narrow'").fetchone()
    print("PASS no approved pair: NO_LAYOUT even with both numbered places empty")

    # Already confirmed: two free places throughout, but a wide truck would need to move.
    db.execute(SEED, ("left", "handoff", "[1,3)", at(10), at(11)))
    db.execute(SEED, ("right", "handoff", "[3,5)", at(11), at(12)))
    assert db.execute("""
        SELECT t, 4 - sum(upper(bays)-lower(bays)) FROM fixed.reservation
        CROSS JOIN (VALUES (%s::timestamptz), (%s::timestamptz)) v(t)
        WHERE dock='handoff' AND slot @> t GROUP BY t ORDER BY t
    """, (at(10, 30), at(11))).fetchall() == [(at(10, 30), 2), (at(11), 2)]
    for width in (1, 2):
        key = f"span-{width}"
        assert assign(db, key, "book", key, 0, "handoff", at(10, 30), at(11, 30), width=width) == FULL
    assert assign(db, "edge", "book", "edge", 0, "handoff", at(11), at(12), width=2) == FIRST

    db.execute(SEED, ("one", "aisle", "[1,2)", at(10), at(12)))
    db.execute(SEED, ("four", "aisle", "[4,5)", at(10), at(12)))
    assert assign(db, "split", "book", "split", 0, "aisle", at(10), at(12), width=2) == FULL
    try:
        db.execute(SEED, ("across", "aisle", "[2,4)", at(10), at(12)))
    except ForeignKeyViolation as error:
        assert error.sqlstate == "23503"
    else:
        raise AssertionError("unlisted adjacent numbers were treated as a usable pair")
    assert assign(db, "two", "book", "two", 0, "aisle", at(10), at(12), width=1) == ("BOOKED", 1, (2,))
    try:
        db.execute(SEED, ("partial", "handoff", "[2,3)", at(10, 55), at(11, 5)))
    except ExclusionViolation as error:
        assert error.sqlstate == "23P01" and error.diag.constraint_name == "no_bay_overlap"
    else:
        raise AssertionError("one position of a wider vehicle was double booked")
    print("PASS fixed bays: 2 free throughout but no continuous bay; exact handoff took 1+2")
    print("PASS aisle: 2+3 rejected (23503), single 2 accepted; partial overlap rejected (23P01)")


def verify_masks(db):
    # Independently enumerate both hours with sets of occupied single positions.
    choices = {1: [(1,), (2,), (3,), (4,)], 2: [(1, 2), (3, 4)]}
    masks = [set(i + 1 for i, flag in enumerate(bits) if flag) for bits in product([0, 1], repeat=4)]
    accepted = {1: 0, 2: 0}
    for left, right in product(masks, repeat=2):
        with db.transaction(force_rollback=True):
            for hour, taken in [(10, left), (11, right)]:
                for i in taken:
                    db.execute(SEED, (f"seed-{hour}-{i}", "probe", f"[{i},{i + 1})", at(hour), at(hour + 1)))
            for width in (1, 2):
                free = next((p for p in choices[width] if set(p).isdisjoint(left | right)), ())
                with db.transaction(force_rollback=True):
                    result = assign(db, "test", "book", "test", 0, "probe", at(10, 30), at(11, 30), width=width)
                    assert result == (("BOOKED", 1, free) if free else FULL), (left, right, width, result)
                accepted[width] += int(bool(free))
    assert accepted == {1: 175, 2: 31}
    assert not db.execute("SELECT 1 FROM fixed.reservation WHERE dock='probe'").fetchone()
    assert not db.execute("SELECT 1 FROM fixed.receipt WHERE request_id='test'").fetchone()
    print("PASS 512 probes rolled back: single 175/256, pair 31/256 accepted, all matched physical positions")


def wide(db, key, action, *args):
    return assign(db, key, action, *args, width=2 if action == "book" else None)


def verify_races(options, db):
    race = partial(race_booking, options, db, command=wide, receipts=sql.Identifier("fixed", "receipt"))
    a = ("a", "book", "A", 0, "race", at(10), at(11))
    b = ("b", "book", "B", 0, "race", at(10), at(11))
    c = ("c", "book", "C", 0, "race", at(10), at(11))
    assert race(a, b, FIRST) == SECOND
    assert wide(db, *c) == FULL
    assert race(("d", "book", "D", 0, "undo", at(10), at(11)),
                ("e", "book", "E", 0, "undo", at(10), at(11)), FIRST, rollback=True) == FIRST
    assert not db.execute("SELECT 1 FROM fixed.reservation WHERE id='D'").fetchone()
    assert not db.execute("SELECT 1 FROM fixed.receipt WHERE request_id='d'").fetchone()
    assert race(("f", "book", "F", 0, "undo", at(10), at(11)),
                ("g", "book", "G", 0, "undo", at(10), at(11)), SECOND) == FULL
    print("PASS pair contention: commit -> 3+4, rollback -> 1+2, last pair had one winner")

    later = ("h", "book", "H", 0, "race", at(11), at(12))
    assert race(later, later, FIRST) == FIRST
    assert wide(db, *later[:-2], at(11).astimezone(timezone(timedelta(hours=8))), at(12)) == FIRST
    assert assign(db, *later, width=1) == ("KEY_CONFLICT", None, ())
    assert wide(db, "dup", *later[1:]) == ("ID_USED", None, ())
    assert wide(db, "fail", "move", "H", 1, "race", at(10), at(12)) == FULL
    assert db.execute("""
        SELECT revision,lower(slot),upper(slot),lower(bays),upper(bays) FROM fixed.reservation
        WHERE id='H' AND NOT cancelled
    """).fetchone() == (1, at(11), at(12), 1, 3)
    assert wide(db, "cancel-wrong", "cancel", "H", 1, "undo") == STALE
    # Keeping the old bay is allowed when it only overlaps the same booking.
    assert wide(db, "extend", "move", "H", 1, "race", at(11), at(13)) == ("MOVED", 2, (1, 2))
    assert race(("move", "move", "B", 1, "race", at(12), at(14)),
                ("stale", "cancel", "B", 1, "race"), ("MOVED", 2, (3, 4))) == STALE
    assert wide(db, "again", "move", "B", 2, "race", at(13), at(14)) == ("MOVED", 3, (1, 2))
    assert wide(db, *b) == SECOND
    assert wide(db, *c) == FULL
    assert wide(db, "c-new", *c[1:]) == SECOND
    release = ("release", "cancel", "B", 3, "race")
    reuse = ("reuse", "book", "N", 0, "race", at(13), at(14))
    assert race(release, reuse, ("CANCELLED", 4, (1, 2))) == FIRST
    assert wide(db, *b) == SECOND
    assert wide(db, *release) == ("CANCELLED", 4, (1, 2))
    assert db.execute("SELECT revision,cancelled FROM fixed.reservation WHERE id='B'").fetchone() == (4, True)
    print("PASS move retained old pair on failure; stale cancel refused; original receipt 3+4 after 1+2 reused")


def verify_key_race(options, db):
    def sized(client, key, width):
        return assign(client, key, "book", key, 0, key, at(8), at(9), width=width)

    for name, undo in (("committed", False), ("aborted", True)):
        result = race_booking(options, db, (name, 2), (name, 1), FIRST, rollback=undo,
                              command=sized, receipts=sql.Identifier("fixed", "receipt"))
        assert result == (("BOOKED", 1, (1,)) if undo else ("KEY_CONFLICT", None, ()))
        width = 1 if undo else 2
        assert db.execute("""
            SELECT payload->>'width', outcome, applied_revision, lower(assigned), upper(assigned)
            FROM fixed.receipt WHERE request_id=%s
        """, (name,)).fetchall() == [(str(width), "BOOKED", 1, 1, 1 + width)]
        assert db.execute("""
            SELECT lower(bays),upper(bays) FROM fixed.reservation WHERE id=%s AND NOT cancelled
        """, (name,)).fetchall() == [(1, 1 + width)]
    print("PASS same key, different width: commit -> KEY_CONFLICT; rollback -> single 1; one receipt each")


def verify_retry(options, db):
    request = ("wait", "book", "wait", 0, "retry", at(10), at(11))
    with psycopg.connect(**options) as owner, owner.transaction():
        owner.execute("SELECT 1 FROM fixed.dock WHERE dock='retry' FOR NO KEY UPDATE")
        try:
            with db.transaction():
                db.execute("SET LOCAL lock_timeout='200ms'")
                wide(db, *request)
        except LockNotAvailable as error:
            assert error.sqlstate == "55P03"
        else:
            raise AssertionError("did not wait for dock lock")
    assert not db.execute("SELECT 1 FROM fixed.receipt WHERE request_id='wait'").fetchone()
    assert not db.execute("SELECT 1 FROM fixed.reservation WHERE id='wait'").fetchone()
    try:
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            wide(db, *request)
    except ValueError as error:
        assert "READ COMMITTED" in str(error)
    else:
        raise AssertionError("used stale snapshot")
    assert wide(db, *request) == wide(db, *request) == FIRST
    assert db.execute("""
        SELECT count(*) FROM fixed.reservation a JOIN fixed.reservation b
        ON a.id < b.id AND a.dock=b.dock AND a.slot && b.slot AND a.bays && b.bays
        WHERE NOT a.cancelled AND NOT b.cancelled
    """).fetchone() == (0,)
    print("PASS timeout 55P03: no booking or receipt; retry took 1+2 once; active collisions=0")


def verify_bays(base, admin):
    admin.execute(Path(__file__).with_name("fixed-bays.sql").read_text(encoding="utf-8"))
    options = dict(base, options=base["options"] + " -c search_path=fixed")
    with psycopg.connect(**options) as db:
        assert db.execute("SELECT current_schema()").fetchone() == ("fixed",)
        db.execute("""
            INSERT INTO fixed.dock VALUES
            ('handoff'),('aisle'),('probe'),('race'),('undo'),('retry'),('committed'),('aborted')
        """)
        db.execute("""
            INSERT INTO fixed.layout
            SELECT dock, span::int4range FROM fixed.dock
            CROSS JOIN (VALUES ('[1,2)'),('[2,3)'),('[3,4)'),('[4,5)'),('[1,3)'),('[3,5)')) x(span)
        """)
        verify_layout(db)
        verify_masks(db)
        verify_races(options, db)
        verify_key_race(options, db)
        verify_retry(options, db)
