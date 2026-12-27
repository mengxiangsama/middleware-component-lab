"""A driver keeps 09:00 after Paraguay changes the civil time rules."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from booking import apply
from rule_change import Offer, Receipt, plan
from verify_commands import race_booking
from verify_upgrade import ZONE, rules


def verify_rule_change(options, db, root):
    old, new = rules(root / "2024.2"), rules(root / "2025.1")
    hour = timedelta(hours=1)
    start = datetime(2025, 4, 7, 13, tzinfo=UTC)
    receipt = Receipt(ZONE, datetime(2025, 4, 7, 9), -4 * hour, start, start + hour)

    def state(key):
        return db.execute("""
            SELECT revision, dock, lower(slot), upper(slot)
            FROM dock_slot WHERE id=%s AND NOT cancelled
        """, (key,)).fetchone()

    def prepare(key, request_id):
        # Archive and rule snapshots are trusted fixture inputs. Read the live
        # slot again, then carry its revision through the conditional UPDATE.
        offered = Offer(key, 1, receipt, old, new)
        revision, dock, first, last = state(key)
        current = replace(offered, revision=revision,
                          receipt=replace(receipt, start_utc=first, end_utc=last))
        candidate = plan(offered, current, "local", -3 * hour)
        assert candidate == (start - hour, start)
        return request_id, "move", key, revision, dock, *candidate

    for key, dock in (("py-a", "asu-1"), ("py-b", "asu-2")):
        assert apply(db, key, "book", key, 0, dock, start, start + hour) == ("BOOKED", 1)
    assert apply(db, "py-prev", "book", "prev", 0, "asu-1", start - hour, start) == ("BOOKED", 1)
    move = prepare("py-a", "py-first")
    assert apply(db, *move) == ("OCCUPIED", None)
    assert state("py-a") == (1, "asu-1", start, start + hour)
    assert apply(db, "py-release", "cancel", "prev", 1) == ("CANCELLED", 2)
    assert apply(db, *move) == ("OCCUPIED", None)
    assert state("py-a") == (1, "asu-1", start, start + hour)
    fresh = prepare("py-a", "py-reconfirmed")
    assert apply(db, *fresh) == ("MOVED", 2)
    assert apply(db, *fresh) == ("MOVED", 2)
    assert state("py-a") == (2, "asu-1", start - hour, start)
    print("PASS clash=OCCUPIED keep=13Z/v1 after_release=OCCUPIED reconfirm=12Z/v2 replay=v2")

    pending = prepare("py-b", "py-delayed")
    dispatch = ("py-dispatch", "move", "py-b", 1, "asu-2", start + hour, start + 2 * hour)
    assert race_booking(options, db, dispatch, pending, ("MOVED", 2)) == ("STALE", None)
    assert apply(db, *pending) == ("STALE", None)
    assert state("py-b") == (2, "asu-2", start + hour, start + 2 * hour)
    assert db.execute("""
        SELECT request_id, outcome FROM dock_request
        WHERE request_id IN ('py-delayed','py-first','py-reconfirmed') ORDER BY request_id
    """).fetchall() == [("py-delayed", "STALE"), ("py-first", "OCCUPIED"), ("py-reconfirmed", "MOVED")]
    print("PASS dispatch=14Z/v2 driver_waited=STALE replay=STALE receipts=3")
