"""Validate the driver's choice before attempting a fixed-duration dock change."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import sys
from unittest import TestCase

from rule_change import Offer, Receipt, plan
from verify_upgrade import ZONE, check, rules


def run(before, after):
    old, new = rules(before), rules(after)
    hour = timedelta(hours=1)
    start = datetime(2025, 4, 7, 13, tzinfo=UTC)
    receipt = Receipt(ZONE, datetime(2025, 4, 7, 9), -4 * hour, start, start + hour)
    offer = Offer("truck-A-17", 7, receipt, old, new)
    check(plan(offer, offer, "keep"), (start, start + hour))
    requested = plan(offer, offer, "local", -3 * hour)
    check(requested, (start - hour, start))
    check(plan(offer, offer, "local", -3 * hour), requested)
    print("keep=13:00Z local=12:00Z duration=60m replay=same")

    reject = TestCase().assertRaises
    for current in (replace(offer, booking_id="truck-B-17"), replace(offer, revision=8),
                    replace(offer, active=old), replace(offer, active=rules(after))):
        reject(ValueError, plan, offer, current, "local", -3 * hour)
    reject(ValueError, plan, offer, offer, "keep", -3 * hour)
    reject(ValueError, plan, offer, offer, "local", -4 * hour)
    reject(ValueError, plan, offer, offer, "auto")
    print("stale=4 rejected invalid=3 rejected")

    # Roll back from permanent UTC-03. Two occurrences of 23:30 are possible.
    t = datetime(2025, 3, 23, 2, 30, tzinfo=UTC)
    slot = Receipt(ZONE, datetime(2025, 3, 22, 23, 30), -3 * hour, t, t + hour)
    fold = Offer("truck-C-19", 2, slot, new, old)
    reject(ValueError, plan, fold, fold, "local")
    check(plan(fold, fold, "local", -3 * hour), (t, t + hour))
    check(plan(fold, fold, "local", -4 * hour), (t + hour, t + 2 * hour))
    t = datetime(2025, 10, 5, 3, 30, tzinfo=UTC)
    slot = Receipt(ZONE, datetime(2025, 10, 5, 0, 30), -3 * hour, t, t + hour)
    gap = Offer("truck-D-21", 1, slot, new, old)
    for offset in (-3 * hour, -4 * hour):
        reject(ValueError, plan, gap, gap, "local", offset)
    check(plan(gap, gap, "keep"), (t, t + hour))
    print("fold=02:30Z/03:30Z missing=rejected gap=keep-only")


if __name__ == "__main__":
    run(*sys.argv[1:])
