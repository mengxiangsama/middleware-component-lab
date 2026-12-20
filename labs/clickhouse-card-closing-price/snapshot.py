"""Small, sealed, single-writer ClickHouse reports. Keep the approved plan outside the batch."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


QUERY = Path(__file__).with_name("closing-price.sql").read_text(encoding="utf-8")
BEIJING = ZoneInfo("Asia/Shanghai")


@dataclass(frozen=True)
class Plan:
    revision: int
    first: date
    last: date
    cutoff_utc: str
    cards: tuple[int, ...]

    def __post_init__(self):
        if type(self.revision) is not int or not 1 <= self.revision < 2**64:
            raise ValueError("expected a positive UInt64 publication")
        # ClickHouse Date must represent the following midnight too.
        if (type(self.first) is not date or type(self.last) is not date
                or not date(1970, 1, 1) <= self.first <= self.last < date(2149, 6, 6)
                or (self.last - self.first).days >= 31):
            raise ValueError("expected 1 to 31 complete report days")
        if (type(self.cards) is not tuple or not self.cards
                or any(type(card) is not int or not 0 <= card < 2**32 for card in self.cards)
                or tuple(sorted(set(self.cards))) != self.cards):
            raise ValueError("expected a sorted, nonempty, unique tuple of UInt32 cards")
        cutoff = datetime.strptime(self.cutoff_utc, "%Y-%m-%d %H:%M:%S.%f")
        if cutoff.isoformat(" ", timespec="milliseconds") != self.cutoff_utc or cutoff.year > 2299:
            raise ValueError("expected a UTC millisecond cutoff")
        edge = datetime.combine(self.last + timedelta(days=1), time.min, BEIJING)
        if cutoff.replace(tzinfo=timezone.utc) < edge:
            raise ValueError("cutoff precedes the last Beijing day close")


@dataclass(frozen=True)
class Draft:
    plan: Plan
    # card, day, state, price, quote time, sequence in the SQL's canonical order.
    rows: tuple[tuple[str, ...], ...]


def capture(db, plan):
    """The plan must come from the reporting job, not from the rows being checked."""
    expected = tuple(map(str, plan.cards))
    scope = db.query("SELECT card_id FROM cards ORDER BY card_id", "TSVRaw")
    if tuple(scope.splitlines()) != expected:
        raise ValueError("card list differs from the approved plan")
    result = []
    for offset in range((plan.last - plan.first).days + 1):
        day = (plan.first + timedelta(days=offset)).isoformat()
        raw = db.query(QUERY, "TSVRaw", params={"report_day": day, "known_before_utc": plan.cutoff_utc})
        rows = [tuple(line.split("\t")) for line in raw.splitlines()]
        if (tuple(row[0] for row in rows) != expected
                or any(len(row) != 6 or row[1] != day for row in rows)):
            raise ValueError("report scope changed during capture")
        conflicts = [row[0] for row in rows if row[2] == "QUOTE_CONFLICT"]
        if conflicts:
            raise ValueError(f"conflicting closing quote on {day}: cards {','.join(conflicts)}")
        if any(row[2] not in ("TODAY", "CARRIED", "NO_QUOTE") for row in rows):
            raise ValueError("unexpected closing quote state")
        result.extend(rows)
    return Draft(plan, tuple(result))


def _stored(db, plan):
    raw = db.query("""SELECT received_cutoff_utc,card_id,report_day,quote_state,price,quote_time_utc,quote_seq
                      FROM card_closing_snapshot WHERE publication={pub:UInt64}
                      ORDER BY report_day,card_id""", "TabSeparated", params={"pub": plan.revision})
    return tuple(tuple(line.split("\t")) for line in raw.splitlines())


def _check(stored, expected):
    if stored != tuple((expected.plan.cutoff_utc, *row) for row in expected.rows):
        raise ValueError("stored publication differs from the sealed report")
    return expected


def _approved(db, plan, reviewed):
    if reviewed.plan != plan:
        raise ValueError("reviewed plan changed")
    expected = capture(db, plan)
    if reviewed.rows != expected.rows:
        raise ValueError("reviewed rows differ from the sealed report")
    return expected


def recover(db, plan, reviewed):
    """Read only. Missing does not prove a timed-out writer has stopped."""
    stored = _stored(db, plan)
    if not stored:
        return None
    return _check(stored, _approved(db, plan, reviewed))


def publish(db, plan, reviewed):
    """Reject a reused number. Resolve an unknown outcome with recover, never a blind insert."""
    if _stored(db, plan):
        raise ValueError("published revision is immutable")
    expected = _approved(db, plan, reviewed)
    # Send only the exact rows we rechecked. No day-by-day append or automatic retry.
    raw = "\n".join("\t".join((str(plan.revision), plan.cutoff_utc, *row)) for row in expected.rows)
    db.query("INSERT INTO card_closing_snapshot "
             "(publication,received_cutoff_utc,card_id,report_day,quote_state,price,quote_time_utc,quote_seq) "
             "FORMAT TabSeparated\n" + raw + "\n")
    return _check(_stored(db, plan), expected)
