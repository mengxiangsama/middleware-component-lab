"""Real bookings, planned closures and immediate resizing share one capacity budget."""
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

import psycopg
from psycopg.errors import CheckViolation, LockNotAvailable

from booking import apply
from capacity_change import resize
from maintenance import plan
from verify_commands import race_booking

BOOKED = ("BOOKED", 1)
PLANNED = ("PLANNED", 1)
FULL = ("OCCUPIED", None)
DENIED = ("EXISTING_BOOKINGS", None)
RESIZED = ("RESIZED", 2)


def calendar(db, t):
    noon, one = t(12), t(13)
    assert apply(db, "base", "book", "van", 0, "day", t(11), t(14)) == BOOKED
    job = ("work", "schedule", "lift", 0, "day", noon, one, 2)
    assert plan(db, *job) == PLANNED
    # Each load alone fits two. Only the combined peak blocks the immediate cut.
    assert resize(db, "day-cut", "day", 1, 2) == DENIED
    assert plan(db, *job[:5], noon.astimezone(timezone.utc), one, 2) == PLANNED
    assert plan(db, *job[:-1], 1) == ("KEY_CONFLICT", None)
    assert apply(db, "work", "book", "lift", 0, "day", noon, one) == ("KEY_CONFLICT", None)
    assert plan(db, "renamed", *job[1:]) == ("ID_USED", None)

    # Both ends look free; only the middle is full. Inspect the interval, not just arrival.
    crossing = ("across", "book", "second", 0, "day", t(11, 30), t(13, 30))
    assert db.execute("""
        SELECT sum(units) FROM shared.dock_load WHERE dock='day' AND slot @> %s
    """, (crossing[-2],)).fetchone() == (1,)
    assert apply(db, *crossing) == FULL
    for name, start, end in (("left", t(11), noon), ("right", one, t(14))):
        assert apply(db, name, "book", name, 0, "day", start, end) == BOOKED
    assert apply(db, "move-left", "move", "left", 1, "day", noon, one) == FULL
    assert db.execute("SELECT upper(slot),revision FROM dock_slot WHERE id='left'").fetchone() == (noon, 1)
    print("PASS day capacity 3: 1 van + 2 blocked at noon; crossing OCCUPIED, noon handoffs accepted")

    def saved():
        return db.execute("""SELECT lower(slot),upper(slot),places,revision,cancelled
                             FROM dock_maintenance WHERE id='lift'""").fetchone()

    assert plan(db, "shift", "revise", "lift", 1, "day", t(11, 45), one, 2) == FULL
    assert plan(db, "more", "revise", "lift", 1, "day", noon, one, 3) == FULL
    assert saved() == (noon, one, 2, 1, False)
    assert plan(db, "less", "revise", "lift", 1, "day", noon, one, 1) == ("REVISED", 2)
    assert plan(db, "late-lift", "cancel", "lift", 1) == ("STALE", None)
    assert saved() == (noon, one, 1, 2, False)
    assert apply(db, *crossing) == FULL
    assert apply(db, "across-new", *crossing[1:]) == BOOKED
    assert plan(db, "release", "cancel", "lift", 2) == ("CANCELLED", 3)
    assert plan(db, *job) == PLANNED
    assert saved() == (noon, one, 1, 3, True)
    assert apply(db, "mid", "book", "mid", 0, "day", noon, one) == BOOKED
    assert db.execute("""SELECT count(*) FROM dock_slot WHERE dock='day' AND NOT cancelled
                         AND slot @> %s""", (noon,)).fetchone() == (3,)
    print("PASS failed changes retained original plan; stale cancel refused, old refusal replayed, noon vans=3")


def weighted(db, t):
    # Compare against a discrete, independent oracle only for these quarter-hour boundaries.
    ticks = [t(11) + timedelta(minutes=i * 15) for i in range(9)]
    assert apply(db, "oracle", "book", "oracle", 0, "grid", ticks[0], ticks[4]) == BOOKED
    for name in ("repair", "inspect"):
        assert plan(db, name, "schedule", name, 0, "grid", ticks[2], ticks[5], 1) == PLANNED
    assert plan(db, "power", "schedule", "power", 0, "grid", ticks[5], ticks[7], 2) == PLANNED
    expected = [1, 1, 3, 3, 2, 2, 2, 0]
    checks = 0
    for i, j in combinations(range(len(ticks)), 2):
        peak = max(expected[i:j])
        bounds = (ticks[i], ticks[j])
        assert db.execute("""SELECT shared.peak_use('grid',tstzrange(%s,%s,'[)'))""",
                          bounds).fetchone() == (peak,)
        for cost in (1, 2, 3):
            with db.transaction(force_rollback=True):
                if cost == 1:
                    actual = apply(db, "probe", "book", "probe", 0, "grid", *bounds)
                    success = BOOKED
                else:
                    actual = plan(db, "probe", "schedule", "probe", 0, "grid", *bounds, cost)
                    success = PLANNED
                assert actual == (success if peak + cost <= 3 else FULL), (i, j, cost, actual)
                checks += 1
    assert checks == 108 and not db.execute("SELECT 1 FROM dock_request WHERE request_id='probe'").fetchall()
    print("PASS overlapping jobs added, adjacent jobs handed off: 36 windows, 108 rolled-back probes")


def contention(options, db, t):
    def send(conn, key, command, *args):
        return command(conn, key, *args)

    def pair(dock, first, second, outcome, rollback=False):
        calls = {
            "book": ("b-" + dock, apply, "book", "van-" + dock, 0, dock, t(11), t(14)),
            "plan": ("p-" + dock, plan, "schedule", "job-" + dock, 0, dock, t(12), t(13), 2),
            "resize": ("r-" + dock, resize, dock, 1, 1),
        }
        db.execute("INSERT INTO dock_capacity(dock,places) VALUES (%s,2)", (dock,))
        won = {"book": BOOKED, "plan": PLANNED, "resize": RESIZED}[first]
        assert race_booking(options, db, calls[first], calls[second], won,
                            rollback=rollback, command=send) == outcome
        assert send(db, *calls[second]) == outcome
        used = db.execute("SELECT coalesce(sum(units),0) FROM dock_load WHERE dock=%s", (dock,)).fetchone()
        committed = second if rollback else first
        assert used == ({"book": 1, "plan": 2, "resize": 0}[committed],)
        capacity = db.execute("SELECT places,revision FROM dock_capacity WHERE dock=%s", (dock,)).fetchone()
        assert capacity == ((1, 2) if first == "resize" else (2, 1))

    pair("vehicle", "book", "plan", FULL)
    pair("job", "plan", "book", FULL)
    pair("rollback", "plan", "book", BOOKED, rollback=True)
    assert not db.execute("SELECT 1 FROM dock_request WHERE request_id='p-rollback'").fetchall()
    pair("job-before", "plan", "resize", DENIED)
    pair("resize-before", "resize", "plan", FULL)
    assert plan(db, "undo", "cancel", "job-job-before", 1) == ("CANCELLED", 2)
    assert resize(db, "r-job-before", "job-before", 1, 1) == DENIED
    assert resize(db, "again", "job-before", 1, 1) == RESIZED
    print("PASS 5 observed waits: booking vs plan, rollback and immediate resize vs future plan")

    request = ("retry-plan", "schedule", "retry", 0, "retry", t(12), t(13), 2)
    with psycopg.connect(**options) as owner, owner.transaction():
        owner.execute("SELECT 1 FROM dock_capacity WHERE dock='retry' FOR NO KEY UPDATE")
        try:
            with db.transaction():
                db.execute("SET LOCAL lock_timeout='200ms'")
                plan(db, *request)
        except LockNotAvailable as error:
            assert error.sqlstate == "55P03"
        else:
            raise AssertionError("expected capacity lock timeout")
    assert not db.execute("SELECT 1 FROM dock_request WHERE request_id='retry-plan'").fetchall()
    assert not db.execute("SELECT 1 FROM dock_maintenance WHERE id='retry'").fetchall()
    assert race_booking(options, db, request, (*request[:-1], 1), PLANNED,
                        command=plan) == ("KEY_CONFLICT", None)
    assert plan(db, *request) == PLANNED
    assert db.execute("SELECT places,revision FROM dock_maintenance WHERE id='retry'").fetchall() == [(2, 1)]
    print("PASS 55P03 left no job or receipt; concurrent same-key retry with altered count refused")


def resize_boundaries(db):
    now = datetime.now(timezone.utc)
    hour = timedelta(hours=1)
    for dock, end in (("finished", now - hour), ("running", now + hour)):
        assert plan(db, dock, "schedule", dock, 0, dock, now - 2 * hour, end, 2) == PLANNED
    assert resize(db, "old", "finished", 1, 1) == RESIZED
    assert resize(db, "active", "running", 1, 1) == DENIED
    assert resize(db, "extra", "running", 1, 4) == RESIZED
    assert db.execute("""SELECT places - shared.peak_use(dock,tstzrange(%s,%s,'[)'))
                        FROM dock_capacity WHERE dock='running'""", (now, now + hour)).fetchone() == (2,)
    print("PASS finished plan ignored, active plan blocked resize, 4 places minus 2 still leaves 2")


def verify_maintenance(base, admin):
    ddl = Path(__file__).with_name("maintenance.sql").read_text(encoding="utf-8")
    for table, trigger in (("dock_slot", "check_peak"), ("dock_capacity", "check_capacity_change")):
        admin.execute(f"ALTER TABLE shared.{table} DISABLE TRIGGER {trigger}")
        try:
            admin.execute(ddl)
        except psycopg.errors.FeatureNotSupported as exc:
            assert "requires current shared" in str(exc)
            admin.execute("ROLLBACK")
        else:
            raise AssertionError("missing maintenance guard")
        finally:
            admin.execute(f"ALTER TABLE shared.{table} ENABLE TRIGGER {trigger}")
        assert admin.execute("SELECT to_regclass('shared.dock_maintenance')").fetchone() == (None,)
    admin.execute(ddl)
    print("PASS disabled booking or capacity trigger rejected before installation (0A000)")
    options = dict(base, options=base["options"] + " -c search_path=shared")
    day = datetime.now(timezone(timedelta(hours=8))) + timedelta(days=1)

    def t(hour, minute=0):
        return day.replace(hour=hour, minute=minute, second=0, microsecond=0)

    with psycopg.connect(**options) as db:
        db.execute("""INSERT INTO dock_capacity(dock,places) VALUES
                      ('day',3),('grid',3),('retry',2),('finished',2),('running',2)""")
        calendar(db, t)
        weighted(db, t)
        contention(options, db, t)
        resize_boundaries(db)
        try:
            db.execute("""UPDATE dock_maintenance SET places=0 WHERE id='retry'""")
        except CheckViolation as exc:
            assert exc.diag.constraint_name == "positive_block"
        else:
            raise AssertionError("invalid plan size accepted")
        assert not db.execute("SELECT 1 FROM dock_request WHERE outcome IS NULL").fetchall()
    assert admin.execute("SELECT count(*) FROM shared.dock_maintenance WHERE dock='grid'").fetchone() == (3,)
