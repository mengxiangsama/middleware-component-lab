"""Physical bay closures and trucks compete for the same approved layout."""
from datetime import datetime, timedelta, timezone
from functools import partial

import psycopg
from psycopg import sql
from psycopg.errors import CheckViolation, ExclusionViolation, LockNotAvailable

from bays import assign, maintain
from verify_bays import FIRST, SECOND, FULL, STALE
from verify_commands import race_booking


def at(hour, minute=0):
    return datetime(2026, 12, 19, hour, minute, tzinfo=timezone.utc)


CLOSED = ("BOOKED", 1, (2,))
CONFLICT = ("KEY_CONFLICT", None, ())


def state(db, key):
    return db.execute("""
        SELECT kind, lower(bays), upper(bays), lower(slot), upper(slot), revision, cancelled
        FROM fixed.reservation WHERE id=%s
    """, (key,)).fetchone()


def check_closures(db):
    plan = ("plan-2", "schedule", "M2", 0, "shop", 2, at(10), at(11))
    assert maintain(db, *plan) == CLOSED, "must close bay 2, not first free bay"
    assert maintain(db, *plan[:-2], at(10).astimezone(timezone(timedelta(hours=8))), at(11)) == CLOSED
    assert maintain(db, *plan[:5], 3, *plan[-2:]) == CONFLICT, "replay changed bay"
    assert assign(db, "plan-2", "book", "M2", 0, "shop", at(10), at(11), width=1) == CONFLICT
    assert assign(db, "reuse-id", "book", "M2", 0, "shop", at(10), at(11), width=1)[0] == "ID_USED"

    def truck(key, start, end):
        return assign(db, key, "book", key, 0, "shop", start, end, width=2)

    assert truck("before", at(9), at(10)) == FIRST
    assert truck("during", at(9, 45), at(11, 15)) == SECOND, "straddling truck must use 3+4"
    assert truck("after", at(11), at(12)) == FIRST
    assert maintain(db, "hit", "schedule", "M3", 0, "shop", 3, at(10), at(11)) == FULL
    assert not state(db, "M3"), "cannot change a closure to a different free bay"
    assert maintain(db, "hit-2", "schedule", "M4", 0, "shop", 2, at(10), at(11)) == FULL
    assert not state(db, "M4")
    assert assign(db, "vehicle-cancel", "cancel", "M2", 1, "shop") == STALE, "vehicle cancelled work"
    assert assign(db, "vehicle-move", "move", "M2", 1, "shop", at(13), at(14)) == STALE
    assert maintain(db, "work-cancel", "cancel", "during", 1, "shop", 3) == STALE
    assert maintain(db, "wrong-position", "cancel", "M2", 1, "shop", 1) == STALE, "wrong bay"
    assert maintain(db, "wrong-dock", "cancel", "M2", 1, "other", 2) == STALE

    original = ("maintenance", 2, 3, at(10), at(11), 1, False)
    assert state(db, "M2") == original
    # A pre-upgrade vehicle writer can still release a closure. It must be retired before enabling jobs.
    with db.transaction(force_rollback=True):
        assert db.execute("""
            UPDATE fixed.reservation SET cancelled=true, revision=revision+1
            WHERE id='M2' AND dock='shop' AND revision=1 AND NOT cancelled
            RETURNING kind, cancelled
        """).fetchone() == ("maintenance", True)
    assert state(db, "M2") == original
    print("PASS old UPDATE without kind cancelled maintenance; control rolled back")
    extend = ("extend-M2", "revise", "M2", 1, "shop", 2, at(10), at(11, 1))
    assert maintain(db, *extend) == FULL, "overrun must preserve next truck"
    assert state(db, "M2") == original
    assert maintain(db, "shorten", "revise", "M2", 1, "shop", 2, at(10), at(10, 45)) == (
        "MOVED", 2, (2,))
    assert maintain(db, "late", "cancel", "M2", 1, "shop", 2) == STALE
    assert truck("short-window", at(10, 30), at(10, 45)) == FULL
    assert truck("freed-tail", at(10, 45), at(11)) == FIRST, "unused tail not released"
    cancel = ("release-2", "cancel", "M2", 2, "shop", 2)
    assert maintain(db, *cancel) == maintain(db, *cancel) == ("CANCELLED", 3, (2,))
    assert maintain(db, *plan) == CLOSED and maintain(db, *extend) == FULL
    assert state(db, "M2") == ("maintenance", 2, 3, at(10), at(10, 45), 3, True)
    assert truck("short-window", at(10, 30), at(10, 45)) == FULL
    assert truck("fresh", at(10, 30), at(10, 45)) == FIRST
    print("PASS bay 2 closed: boundary trucks 1+2, crossing 3+4; extending by 1 min refused")
    print("PASS kind, dock, bay and revision protected; cancelled v3; replay v1; fresh truck 1+2")


def check_layout(db):
    assert maintain(db, "missing", "schedule", "X", 0, "other", 5, at(10), at(11)) == (
        "NO_LAYOUT", None, ())
    for invalid in (True, 0, -1, 1.5, 2**31 - 1, None):
        try:
            maintain(db, "invalid", "schedule", "X", 0, "other", invalid, at(10), at(11))
        except ValueError:
            continue
        raise AssertionError("invalid bay accepted")
    for bay in (2, 3):
        key = f"block-{bay}"
        assert maintain(db, key, "schedule", key, 0, "other", bay, at(10), at(11)) == (
            "BOOKED", 1, (bay,))
    assert assign(db, "gap", "book", "gap", 0, "other", at(10), at(11), width=2) == FULL
    for kind, hour, error, name in [
        ("truck", 10, ExclusionViolation, "no_bay_overlap"),
        ("maintenance", 12, CheckViolation, "valid_bay_use"),
    ]:
        try:
            with db.transaction():
                db.execute("""
                    INSERT INTO fixed.reservation(id,dock,bays,slot,kind)
                    VALUES ('bypass','other','[1,3)',tstzrange(%s,%s,'[)'),%s)
                """, (at(hour), at(hour+1), kind))
        except error as exc:
            assert exc.diag.constraint_name == name
        else:
            raise AssertionError(f"missing {name}")
    for bay in (1, 4):
        key = f"single-{bay}"
        assert assign(db, key, "book", key, 0, "other", at(10), at(11), width=1) == (
            "BOOKED", 1, (bay,))
    print("PASS bays 2 and 3 closed: two singles but no pair; raw overlap 23P01, wide closure 23514")


def dispatch(db, key, action, *args):
    if action == "book":
        return assign(db, key, action, *args, width=2)
    return maintain(db, key, action, *args)


def check_races(options, db):
    race = partial(race_booking, options, db, command=dispatch, receipts=sql.Identifier("fixed", "receipt"))
    for dock in ("work-first", "truck-first", "abort"):
        job = (dock+"-j", "schedule", dock+"-job", 0, dock, 2, at(10), at(11))
        car = (dock+"-t", "book", dock+"-truck", 0, dock, at(10), at(11))
        if dock == "work-first":
            assert race(job, car, CLOSED) == SECOND
        elif dock == "truck-first":
            assert race(car, job, FIRST) == FULL, "occupied bay must not fall back"
            assert not state(db, job[2])
        else:
            assert race(job, car, CLOSED, rollback=True) == FIRST
            assert not state(db, job[2])
            assert not db.execute("SELECT 1 FROM fixed.receipt WHERE request_id=%s", (job[0],)).fetchone()

    same = ("same-key", "schedule", "same-job", 0, "work-first", 2, at(12), at(13))
    assert race(same, (*same[:5], 1, *same[-2:]), CLOSED) == CONFLICT
    change = ("job-change", "revise", "same-job", 1, "work-first", 2, at(12), at(13, 30))
    remove = ("job-remove", "cancel", "same-job", 1, "work-first", 2)
    assert race(change, remove, ("MOVED", 2, (2,))) == STALE
    assert state(db, "same-job") == ("maintenance", 2, 3, at(12), at(13, 30), 2, False)
    with psycopg.connect(**options) as leader, leader.transaction():
        leader.execute("SELECT dock FROM fixed.dock WHERE dock='abort' FOR NO KEY UPDATE")
        job = ("timed-out", "schedule", "retry-job", 0, "abort", 2, at(12), at(13))
        try:
            with db.transaction():
                db.execute("SET LOCAL lock_timeout='200ms'")
                maintain(db, *job)
        except LockNotAvailable as error:
            assert error.sqlstate == "55P03"
        else:
            raise AssertionError("missing timeout")
        assert not state(db, job[2])
        assert not db.execute("SELECT 1 FROM fixed.receipt WHERE request_id=%s", (job[0],)).fetchone()
    assert maintain(db, *job) == maintain(db, *job) == CLOSED
    assert db.execute("""
        SELECT count(*) FROM fixed.reservation a JOIN fixed.reservation b
        ON a.id < b.id AND a.dock=b.dock AND a.slot && b.slot AND a.bays && b.bays
        WHERE NOT a.cancelled AND NOT b.cancelled
    """).fetchone() == (0,)
    print("PASS 5 waits: work first, truck first, rollback, changed target, stale cancel; 55P03 retry; collisions=0")


def verify_bay_maintenance(options, db):
    docks = ["shop", "other", "work-first", "truck-first", "abort"]
    db.execute("INSERT INTO fixed.dock SELECT unnest(%s::text[])", (docks,))
    db.execute("""
        INSERT INTO fixed.layout SELECT dock, span::int4range FROM fixed.dock
        CROSS JOIN (VALUES ('[1,2)'),('[2,3)'),('[3,4)'),('[4,5)'),('[1,3)'),('[3,5)')) x(span)
        WHERE dock=ANY(%s)
    """, (docks,))
    check_closures(db)
    check_layout(db)
    check_races(options, db)
