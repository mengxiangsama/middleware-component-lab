from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo


class BookingTimeError(ValueError):
    """Unresolvable input; repair it before creating or modifying a booking."""


def utc_candidates(local: datetime, warehouse_zone: str) -> tuple[datetime, ...]:
    return candidates_in_zone(local, ZoneInfo(warehouse_zone))


def candidates_in_zone(local: datetime, zone: ZoneInfo) -> tuple[datetime, ...]:
    """Use the supplied rule snapshot even when another version has the same key."""
    if local.tzinfo is not None:
        raise BookingTimeError("expected a naive wall-clock time")
    instants = set()
    for fold in (0, 1):
        instant = local.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        # Attaching ZoneInfo never by itself proves the wall time exists.
        if instant.astimezone(zone).replace(tzinfo=None) == local:
            instants.add(instant)
    return tuple(sorted(instants))


def resolve(local: datetime, warehouse_zone: str, offset: timedelta | None = None) -> datetime:
    candidates = utc_candidates(local, warehouse_zone)
    if not candidates:
        raise BookingTimeError("nonexistent local time")
    if offset is not None:
        zone = ZoneInfo(warehouse_zone)
        candidates = tuple(t for t in candidates if t.astimezone(zone).utcoffset() == offset)
        if not candidates:
            raise BookingTimeError("offset does not belong to this local time and warehouse")
    if len(candidates) != 1:
        raise BookingTimeError("ambiguous local time; select a displayed offset")
    return candidates[0]


def occupancy(local: datetime, warehouse_zone: str, minutes: int,
              offset: timedelta | None = None) -> tuple[datetime, datetime]:
    if type(minutes) is not int or minutes <= 0:
        raise BookingTimeError("positive elapsed minutes required")
    start = resolve(local, warehouse_zone, offset)
    return start, start + timedelta(minutes=minutes)
