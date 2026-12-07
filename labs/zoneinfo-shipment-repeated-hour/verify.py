from collections import defaultdict
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

WAREHOUSE_ZONE = ZoneInfo("America/Los_Angeles")
ROWS = [
    ("000021", "2026-11-01T08:30:00Z", 1190),
    ("000042", "2026-11-01T09:30:00Z", 2600),
    ("000057", "2026-11-01T10:00:00Z", 500),
]


def report(rows, business_zone):
    buckets = defaultdict(int)
    for _, occurred_at, cents in rows:
        received = datetime.fromisoformat(occurred_at)
        if received.utcoffset() is None:
            raise ValueError("an offset is required")
        instant = received.astimezone(UTC)
        hour = instant.replace(minute=0, second=0, microsecond=0)
        buckets[hour] += cents
    return [
        (hour.isoformat(), hour.astimezone(business_zone).isoformat(), cents)
        for hour, cents in sorted(buckets.items())
    ]


def main():
    local = [
        datetime.fromisoformat(stamp).astimezone(WAREHOUSE_ZONE)
        for _, stamp, _ in ROWS
    ]
    assert (local[0].fold, local[1].fold) == (0, 1)
    assert local[0].utcoffset() != local[1].utcoffset()
    assert local[0].timestamp() + 3600 == local[1].timestamp()
    assert local[0] == local[1]  # same ZoneInfo object: fold is ignored by equality
    wrong = defaultdict(int)
    for local_time, (_, _, cents) in zip(local, ROWS):
        hour = local_time.replace(minute=0, second=0, microsecond=0)
        wrong[hour] += cents
    assert len(wrong) == 2 and sorted(wrong.values()) == [500, 3790]
    print("local datetime keys collapse the two 01:00 buckets:", list(wrong.values()))

    expected = [
        ("2026-11-01T08:00:00+00:00", "2026-11-01T01:00:00-07:00", 1190),
        ("2026-11-01T09:00:00+00:00", "2026-11-01T01:00:00-08:00", 2600),
        ("2026-11-01T10:00:00+00:00", "2026-11-01T02:00:00-08:00", 500),
    ]
    actual = report(ROWS, WAREHOUSE_ZONE)
    assert actual == expected
    assert report(reversed(ROWS), WAREHOUSE_ZONE) == expected
    assert sum(wrong.values()) == sum(row[2] for row in actual) == 4290
    for row in actual:
        print("UTC bucket, local label, cents:", *row)
    try:
        report([("000021", "2026-11-01T01:30:00", 1190)], WAREHOUSE_ZONE)
    except ValueError:
        print("ambiguous offset-free source timestamp rejected")
    else:
        raise AssertionError("unsafe source timestamp accepted")


if __name__ == "__main__":
    main()
