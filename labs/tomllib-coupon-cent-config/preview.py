"""Single-process preview of one limited-scope coupon. Prices are server-side cents."""
from dataclasses import dataclass
from decimal import Context, Decimal, Inexact, InvalidOperation
from pathlib import Path
from threading import Lock
import tomllib

FLOOR = Decimal("0.01")
LIMIT = Decimal("10000")


def _parse(text):
    try:
        data = tomllib.loads(text, parse_float=Decimal)
    except InvalidOperation as exc:
        raise ValueError("invalid decimal") from exc
    if set(data) != {"coupon"} or type(data["coupon"]) is not dict:
        raise ValueError("expected one coupon table")
    return data["coupon"]


def _cents(amount):
    if type(amount) is int:
        amount = Decimal(amount)
    if type(amount) is not Decimal or not amount.is_finite() or not FLOOR <= amount <= LIMIT:
        raise ValueError("invalid coupon minimum")
    context = Context(prec=12, traps=[Inexact, InvalidOperation])
    try:
        dollars = context.quantize(amount, FLOOR)
    except (Inexact, InvalidOperation) as exc:
        raise ValueError("minimum must be whole cents") from exc
    return int(context.multiply(dollars, Decimal(100)))


def threshold_cents(text):
    """Amount-only example. Never use this to decide scope."""
    return _cents(_parse(text).get("minimum"))


@dataclass(frozen=True)
class Rule:
    revision: int
    minimum: int
    spus: frozenset[str]


def parse_rule(text):
    table = _parse(text)
    if set(table) != {"revision", "minimum", "spus"}:
        raise ValueError("expected revision, minimum and spus")
    revision, codes = table["revision"], table["spus"]
    if type(revision) is not int or revision <= 0:
        raise ValueError("invalid revision")
    if type(codes) is not list or not codes or any(
        type(code) is not str or not code or code != code.strip() for code in codes
    ) or len(set(codes)) != len(codes):
        raise ValueError("expected distinct nonempty SPU identifiers")
    return Rule(revision, _cents(table["minimum"]), frozenset(codes))


class Preview:
    def __init__(self, path):
        self._lock = Lock()
        self._rule = parse_rule(Path(path).read_text(encoding="utf-8"))

    def reload(self, path):
        candidate = parse_rule(Path(path).read_text(encoding="utf-8"))
        with self._lock:
            if candidate.revision < self._rule.revision:
                raise ValueError("stale revision")
            if candidate.revision == self._rule.revision:
                if candidate != self._rule:
                    raise ValueError("conflicting revision")
                return False
            self._rule = candidate
            return True

    def quote_cart(self, selected_lines):
        """Validate server-side (cart line ID, SPU, cents) before filtering by SPU."""
        def checked_lines():
            seen = set()
            for line_id, spu, cents in selected_lines:
                if type(line_id) is not int or line_id <= 0:
                    raise ValueError("invalid cart line ID")
                if line_id in seen:
                    raise ValueError("duplicate cart line ID")
                seen.add(line_id)
                yield spu, cents

        return self.quote(checked_lines())

    def quote(self, selected_lines):
        """For rows already guaranteed unique by the caller."""
        with self._lock:
            rule = self._rule
        total = 0
        for spu, line_cents in selected_lines:
            if type(spu) is not str or not spu or spu != spu.strip():
                raise ValueError("invalid SPU")
            if type(line_cents) is not int or line_cents < 0:
                raise ValueError("invalid line amount")
            if spu in rule.spus:
                total += line_cents
        return rule.revision, total, total >= rule.minimum
