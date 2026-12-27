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


@dataclass(frozen=True)
class Offer:
    """Trusted server snapshot for one active booking and two pinned rule objects."""
    booking_id: str
    revision: int
    receipt: Receipt
    original: ZoneInfo
    active: ZoneInfo


def plan(offered: Offer, current: Offer, choice: str,
         offset: timedelta | None = None) -> tuple[datetime, datetime]:
    """Return a proposed UTC interval only. No capacity check or reservation write."""
    if (offered != current or offered.original is not current.original
            or offered.active is not current.active):
        raise ValueError("refresh offer")
    receipt = current.receipt
    review = audit(receipt, current.original, current.active)
    if choice == "keep" and offset is None:
        return receipt.start_utc, receipt.end_utc
    if choice != "local" or offset is None:
        raise ValueError("choose keep or a displayed local offset")
    matches = [t for t in review.starts_for_original_clock
               if t.astimezone(current.active).utcoffset() == offset]
    if len(matches) != 1:
        raise ValueError("unavailable local choice")
    start = matches[0]
    return start, start + (receipt.end_utc - receipt.start_utc)
