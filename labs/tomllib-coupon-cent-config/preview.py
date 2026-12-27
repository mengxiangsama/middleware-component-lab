"""Local preview of one limited-scope coupon. Prices are server-side cents."""
from contextlib import closing
from dataclasses import dataclass
from decimal import Context, Decimal, Inexact, InvalidOperation
from pathlib import Path
import sqlite3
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


def _newer(candidate, current):
    if candidate.revision < current.revision:
        raise ValueError("stale revision")
    if candidate.revision == current.revision:
        if candidate != current:
            raise ValueError("conflicting revision")
        return False
    return True


class _Quotes:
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
        rule = self._snapshot()
        total = 0
        for spu, line_cents in selected_lines:
            if type(spu) is not str or not spu or spu != spu.strip():
                raise ValueError("invalid SPU")
            if type(line_cents) is not int or line_cents < 0:
                raise ValueError("invalid line amount")
            if spu in rule.spus:
                total += line_cents
        return rule.revision, total, total >= rule.minimum


class Preview(_Quotes):
    def __init__(self, path):
        self._lock = Lock()
        self._rule = parse_rule(Path(path).read_text(encoding="utf-8"))

    def reload(self, path):
        candidate = parse_rule(Path(path).read_text(encoding="utf-8"))
        with self._lock:
            if not _newer(candidate, self._rule):
                return False
            self._rule = candidate
            return True

    def _snapshot(self):
        with self._lock:
            return self._rule


class StoredPreview(_Quotes):
    """One coupon per trusted local database. Bootstrap is an explicit operation."""

    @classmethod
    def bootstrap(cls, database, approved):
        text = Path(approved).read_text(encoding="utf-8")
        parse_rule(text)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE active_rule (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)")
            db.execute("INSERT INTO active_rule VALUES (1, ?)", (text,))
        return cls(database)

    def __init__(self, database):
        self._uri = Path(database).absolute().as_uri() + "?mode=rw"

    @staticmethod
    def _read(db):
        row = db.execute("SELECT body FROM active_rule WHERE id=1").fetchone()
        if row is None:
            raise ValueError("missing approved rule")
        return parse_rule(row[0])

    def _snapshot(self):
        with closing(sqlite3.connect(self._uri, uri=True)) as db:
            return self._read(db)

    def reload(self, path):
        text = Path(path).read_text(encoding="utf-8")
        candidate = parse_rule(text)
        with closing(sqlite3.connect(self._uri, uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not _newer(candidate, self._read(db)):
                return False
            db.execute("UPDATE active_rule SET body=? WHERE id=1", (text,))
        return True
