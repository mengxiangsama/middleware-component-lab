"""Replay real Paraguay rules without switching the process zoneinfo search path."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from rule_change import Receipt, audit

ZONE = "America/Asuncion"


def rules(root):
    with (Path(root) / "tzdata" / "zoneinfo" / ZONE).open("rb") as stream:
        return ZoneInfo.from_file(stream, key=ZONE)


def check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def run(before, after):
    old, new = rules(before), rules(after)
    hour = timedelta(hours=1)
    start = datetime(2025, 4, 7, 13, tzinfo=UTC)
    slot = Receipt(ZONE, datetime(2025, 4, 7, 9), -4 * hour, start, start + hour)
    result = audit(slot, old, new)
    check(result.status, "START_SHIFT")
    check(result.displayed_start.isoformat(), "2025-04-07T10:00:00-03:00")
    check(result.displayed_end.isoformat(), "2025-04-07T11:00:00-03:00")
    check(result.starts_for_original_clock, (start - hour,))
    # A second truck has a confirmed [12:00, 13:00) UTC reservation.
    other = (start - hour, start)

    def overlaps(t):
        return t < other[1] and other[0] < t + hour

    check(overlaps(slot.start_utc), False)
    check(overlaps(result.starts_for_original_clock[0]), True)
    check(audit(slot, old, new), result)
    check((slot.start_utc, slot.end_utc), (start, start + hour))
    print("CHECK booked=13:00Z-14:00Z local=09:00->10:00 keep=clear rebook09=12:00Z:conflict")

    # At the transition the start still agrees but the displayed end diverges.
    t = datetime(2025, 3, 23, 2, 30, tzinfo=UTC)
    edge = Receipt(ZONE, datetime(2025, 3, 22, 23, 30), -3 * hour, t, t + hour)
    check(audit(edge, old, new).status, "END_SHIFT")
    check(audit(edge, old, new).displayed_end.isoformat(), "2025-03-23T00:30:00-03:00")
    second = replace(edge, offset=-4 * hour, start_utc=t + hour, end_utc=t + 2 * hour)
    check(audit(second, old, new).status, "START_SHIFT")
    check(audit(slot, old, old).status, "STABLE")
    print("CHECK first_23:30=END_SHIFT second_23:30=START_SHIFT same_rules=STABLE")

    # A rollback can turn a once-valid wall time into a gap or a repeated hour.
    fold = audit(edge, new, old)
    check((fold.status, fold.starts_for_original_clock), ("REVIEW_FOLD", (t, t + hour)))
    oct_start = datetime(2025, 10, 5, 3, 30, tzinfo=UTC)
    october = Receipt(ZONE, datetime(2025, 10, 5, 0, 30), -3 * hour, oct_start, oct_start + hour)
    gap = audit(october, new, old)
    check((gap.status, gap.starts_for_original_clock), ("GAP", ()))
    print("CHECK rollback repeated=2 gap=0")

    for bad in (replace(slot, offset=-3 * hour), replace(slot, zone="UTC"),
                replace(slot, local=slot.local + hour), replace(slot, end_utc=start)):
        try:
            audit(bad, old, new)
        except ValueError:
            continue
        raise AssertionError("inconsistent receipt accepted")
    print("CHECK invalid_receipts=4 rejected replay=same")


if __name__ == "__main__":
    run(*sys.argv[1:])
