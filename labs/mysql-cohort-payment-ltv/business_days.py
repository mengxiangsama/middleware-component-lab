"""Build a versioned local-day calendar from pinned IANA rules before report ingestion."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def midnight_utc(day, tz):
    blank = datetime.combine(day, time.min)
    candidates = set()
    for fold in (0, 1):
        instant = blank.replace(tzinfo=tz, fold=fold).astimezone(timezone.utc)
        if instant.astimezone(tz).replace(tzinfo=None) == blank:
            candidates.add(instant)
    if len(candidates) != 1:
        raise ValueError(f"{tz.key} {day}: midnight is ambiguous or nonexistent; require a calendar policy")
    # MySQL DATETIME stores a UTC wall-clock value without converting a session time zone.
    return candidates.pop().replace(tzinfo=None)


def bounds(day, zone):
    tz = ZoneInfo(zone)
    first, end = midnight_utc(day, tz), midnight_utc(day + timedelta(days=1), tz)
    if first >= end:
        raise ValueError("Local day must have positive duration")
    return first, end
