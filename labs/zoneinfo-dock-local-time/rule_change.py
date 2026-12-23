"""Read-only audit of fixed-duration dock reservations under two rule sets."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from booking_time import candidates_in_zone


@dataclass(frozen=True)
class Receipt:
    zone: str
    local: datetime
    offset: timedelta
    start_utc: datetime
    end_utc: datetime


@dataclass(frozen=True)
class Review:
    status: str
    displayed_start: datetime
    displayed_end: datetime
    starts_for_original_clock: tuple[datetime, ...]


def audit(receipt: Receipt, old: ZoneInfo, new: ZoneInfo) -> Review:
    """Keep both UTC endpoints. Never choose a new slot on the driver's behalf."""
    if not receipt.zone or old.key != receipt.zone or new.key != receipt.zone:
        raise ValueError("wrong warehouse zone")
    start, end = receipt.start_utc, receipt.end_utc
    if start.tzinfo is not UTC or end.tzinfo is not UTC or end <= start:
        raise ValueError("invalid UTC interval")
    original = start.astimezone(old)
    if original.replace(tzinfo=None) != receipt.local or original.utcoffset() != receipt.offset:
        raise ValueError("receipt disagrees with original rules")

    shown_start = start.astimezone(new)
    shown_end = end.astimezone(new)
    choices = candidates_in_zone(receipt.local, new)
    # Aware equality may compare the same instant even when local labels differ.
    if not choices:
        status = "GAP"
    elif len(choices) > 1:
        status = "REVIEW_FOLD"
    elif choices[0] != start:
        status = "START_SHIFT"
    elif shown_end.utcoffset() != end.astimezone(old).utcoffset():
        status = "END_SHIFT"
    else:
        status = "STABLE"
    return Review(status, shown_start, shown_end, choices)
