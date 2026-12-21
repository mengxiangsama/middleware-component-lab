"""Driver-selected start and end times through a real single-bay booking transaction."""
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

from booking import apply, apply_local
from verify_commands import race_booking

LA = "America/Los_Angeles"
PDT, PST = timedelta(hours=-7), timedelta(hours=-8)
BOOKED, BUSY = ("BOOKED", 1), ("OCCUPIED", None)
ZONES = {"la-1": LA, "la-2": LA, "la-3": LA}


def fall(hour, minute):
    return datetime(2026, 11, 1, hour, minute)


def spring(hour, minute):
    return datetime(2026, 3, 8, hour, minute)


def control(conn):
    # Bare wall time: PostgreSQL and Python pick opposite occurrences by default.
    naive = fall(1, 30)
    zone = ZoneInfo(LA)
    guessed = naive.replace(tzinfo=zone).astimezone(UTC)
    chosen, = conn.execute(
        "SELECT %s::timestamp AT TIME ZONE %s", (naive, LA)
    ).fetchone()
    assert (guessed, chosen) == (fall(8, 30).replace(tzinfo=UTC), fall(9, 30).replace(tzinfo=UTC))

    # An aware but nonexistent input can block a real truck an hour later.
    with conn.transaction(force_rollback=True):
        start = spring(2, 30).replace(tzinfo=zone)
        end = spring(2, 45).replace(tzinfo=zone)
        assert apply(conn, "tz-guess", "book", "tz-ghost", 0, "la-1", start, end) == BOOKED
        actual, = conn.execute(
            "SELECT lower(slot) AT TIME ZONE %s FROM dock_slot WHERE id='tz-ghost'", (LA,)
        ).fetchone()
        assert actual == spring(3, 30)
        assert apply(conn, "tz-real", "book", "tz-real", 0, "la-1",
                     spring(3, 30).replace(tzinfo=zone), spring(3, 45).replace(tzinfo=zone)) == BUSY
    assert not conn.execute("SELECT 1 FROM dock_request WHERE request_id LIKE 'tz-%'").fetchall()
    assert not conn.execute("SELECT 1 FROM dock_slot WHERE id LIKE 'tz-%'").fetchall()
    print("CONTROL 01:30 Python=08:30Z PostgreSQL=09:30Z; 02:30 blocked 03:30; rolled back")


def verify_local(options, observer):
    control(observer)
    local = partial(apply_local, dock_zones=ZONES)
    # Use a warehouse-zone session for writes and the independent UTC session for reads.
    writers = dict(options, options="-c statement_timeout=7000 -c timezone=America/Los_Angeles")
    race = partial(race_booking, writers, observer, command=local)

    def check(key, revision, start, end):
        row = observer.execute("""
            SELECT revision, lower(slot), upper(slot) FROM dock_slot WHERE id=%s AND NOT cancelled
        """, (key,)).fetchone()
        assert row == (revision, start.replace(tzinfo=UTC), end.replace(tzinfo=UTC)), row

    def request(key):
        return observer.execute("""
            SELECT payload, outcome, applied_revision FROM dock_request WHERE request_id=%s
        """, (key,)).fetchone()

    with psycopg.connect(**writers) as conn:
        assert conn.execute("SHOW TimeZone").fetchone() == (LA,)
        assert observer.execute("SHOW TimeZone").fetchone() == ("UTC",)
        early = ("tz-a", "book", "tz-A", 0, "la-1", fall(1, 15), fall(1, 45), PDT, PDT)
        late = (*early[:-2], PST, PST)
        assert race(early, late, BOOKED) == ("KEY_CONFLICT", None)
        # A second connection in UTC can replay the local command. A different
        # command contract cannot silently inherit the original decision.
        assert local(observer, *early) == BOOKED
        conflict = ("KEY_CONFLICT", None)
        assert apply(observer, *early[:5], fall(8, 15).replace(tzinfo=UTC),
                     fall(8, 45).replace(tzinfo=UTC)) == conflict
        assert apply_local(observer, *early, dock_zones={"la-1": "America/Phoenix"}) == conflict
        assert request("tz-a")[0]["local"]["zone"] == LA
        print("PASS local replay across sessions; UTC-only request or changed zone KEY_CONFLICT")
        assert local(conn, "tz-b", "book", "tz-B", *late[3:]) == BOOKED
        check("tz-A", 1, fall(8, 15), fall(8, 45))
        check("tz-B", 1, fall(9, 15), fall(9, 45))
        print("PASS same display 01:15-01:45 A=08:15Z B=09:15Z; same key changed offset=KEY_CONFLICT")

        for start, end, left, right, why in [
            (spring(2, 30), spring(4, 0), PST, PDT, "nonexistent"),
            (spring(1, 45), spring(2, 30), PST, PDT, "nonexistent"),
            (fall(1, 15), fall(1, 45), None, PST, "ambiguous"),
            (fall(1, 15), fall(1, 45), PDT, None, "ambiguous"),
            (fall(1, 15), fall(2, 0), PDT, PDT, "offset"),
            (fall(1, 15), fall(1, 45), PST, PDT, "non-empty"),
            (fall(1, 30), fall(1, 30), PST, PST, "non-empty"),
        ]:
            try:
                local(conn, "tz-invalid", "move", "tz-A", 1, "la-1", start, end, left, right)
            except ValueError as exc:
                assert why in str(exc), exc
            else:
                raise AssertionError((start, end, why))
            assert request("tz-invalid") is None
            check("tz-A", 1, fall(8, 15), fall(8, 45))
        print("PASS 7 invalid moves: no receipt, A still at 08:15Z v1")

        occupied = ("tz-busy", "move", "tz-A", 1, *late[4:])
        assert local(conn, *occupied) == BUSY
        check("tz-A", 1, fall(8, 15), fall(8, 45))
        assert apply(conn, "tz-cancel-b", "cancel", "tz-B", 1) == ("CANCELLED", 2)
        assert local(conn, *occupied) == BUSY  # prior receipt, not a fresh attempt
        move = ("tz-move", *occupied[1:])
        take = ("tz-take", "book", "tz-C", *early[3:])
        assert race(move, take, ("MOVED", 2), rollback=True) == BUSY
        assert request("tz-move") is None
        check("tz-A", 1, fall(8, 15), fall(8, 45))
        assert race(move, ("tz-take-next", *take[1:]), ("MOVED", 2)) == BOOKED
        assert local(conn, *move) == ("MOVED", 2)
        assert apply(conn, "tz-stale", "cancel", "tz-A", 1) == ("STALE", None)
        assert local(conn, *early) == BOOKED
        check("tz-A", 2, fall(9, 15), fall(9, 45))
        check("tz-C", 1, fall(8, 15), fall(8, 45))
        print("PASS move to second occurrence: busy retained v1; rollback kept v1; commit A v2, C took first; old cancel STALE")

        bridge = ("tz-span", "book", "tz-D", 0, "la-2", fall(1, 30), fall(1, 30), PDT, PST)
        overlap = ("tz-overlap", "book", "tz-E", 0, "la-2", *late[5:])
        assert race(bridge, overlap, BOOKED) == BUSY
        assert local(conn, "tz-touch", "book", "tz-F", 0, "la-2",
                     fall(1, 30), fall(2, 0), PST, PST) == BOOKED
        check("tz-D", 1, fall(8, 30), fall(9, 30))
        check("tz-F", 1, fall(9, 30), fall(10, 0))
        payload, outcome, revision = request("tz-span")
        assert (outcome, revision) == BOOKED
        assert payload["local"] == {"zone": LA, "start": "2026-11-01T01:30:00-07:00",
                                    "end": "2026-11-01T01:30:00-08:00"}
        assert payload["start"] == "2026-11-01T08:30:00+00:00"
        assert payload["end"] == "2026-11-01T09:30:00+00:00"
        print("PASS 01:30-07 to 01:30-08 = 60 min; overlap OCCUPIED; touch BOOKED; both offsets saved")

        assert local(conn, "tz-short", "book", "tz-G", 0, "la-3",
                     fall(1, 50), fall(1, 10), PDT, PST) == BOOKED
        check("tz-G", 1, fall(8, 50), fall(9, 10))
        spring_request = ("tz-spring", "book", "tz-H", 0, "la-3")
        try:
            local(conn, *spring_request, spring(2, 30), spring(3, 15))
        except ValueError as exc:
            assert "nonexistent" in str(exc)
        else:
            raise AssertionError("accepted nonexistent start")
        assert request("tz-spring") is None
        assert not observer.execute("SELECT 1 FROM dock_slot WHERE id='tz-H'").fetchall()
        assert local(conn, *spring_request, spring(1, 45), spring(3, 15)) == BOOKED
        assert local(observer, *spring_request, spring(1, 45), spring(3, 15), PST, PDT) == BOOKED
        print("PASS spring gap: no slot or receipt; corrected request and explicit offsets replay v1")
        check("tz-H", 1, spring(9, 45), spring(10, 15))
        assert observer.execute("""
            SELECT count(*), sum(extract(epoch FROM (upper(slot)-lower(slot))))/60
            FROM dock_slot WHERE id LIKE 'tz-%' AND NOT cancelled
        """).fetchone() == (6, 200)
        print("PASS fall 01:50 to 01:10 = 20 min; spring 01:45 to 03:15 = 30 min; 6 active, 200 min")

        # Compare the original offset with the live allocation in one statement.
        query = Path(__file__).with_name("local_receipt.sql").read_text(encoding="utf-8")
        current = (2, False, "la-1", fall(9, 15), fall(9, 45))
        assert observer.execute(query, ("tz-a",)).fetchone() == (
            "BOOKED", 1, LA, "2026-11-01T01:15:00-07:00", "2026-11-01T01:45:00-07:00", *current)
        assert observer.execute(query, ("tz-busy",)).fetchone() == (
            "OCCUPIED", None, LA, "2026-11-01T01:15:00-08:00", "2026-11-01T01:45:00-08:00", *current)
        assert observer.execute(query, ("tz-b",)).fetchone() == (
            "BOOKED", 1, LA, "2026-11-01T01:15:00-08:00", "2026-11-01T01:45:00-08:00",
            2, True, None, None, None)
        assert observer.execute(query, ("tz-invalid",)).fetchone() is None
        print("PASS receipt A v1 at -07:00 vs active v2 09:15Z; B v1 cancelled at v2, no active slot")
        assert observer.execute(query, ("tz-cancel-b",)).fetchone() is None
        # Rejected new bookings must not present another truck's slot as their own.
        reused = ("tz-reused", "book", "tz-A", 0, "la-3", fall(3, 0), fall(3, 30))
        assert local(conn, *reused) == ("ID_USED", None)
        assert observer.execute(query, ("tz-reused",)).fetchone() == (
            "ID_USED", None, LA, "2026-11-01T03:00:00-08:00", "2026-11-01T03:30:00-08:00",
            None, None, None, None, None)
        check("tz-A", 2, fall(9, 15), fall(9, 45))
        print("PASS local receipts exclude cancel commands; ID_USED did not expose A's slot")
