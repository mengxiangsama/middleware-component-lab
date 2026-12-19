"""A bounded award preview and one durable eligibility list per tenant/activity/round."""
from contextlib import closing
from dataclasses import astuple, dataclass
import json
from pathlib import Path
import re
import sqlite3


CUTOFF = Path(__file__).with_name("cutoff.lua").read_text()
MAX_CANDIDATES = 100


class Rejected(Exception):
    """Do not publish or silently change the approved rules."""


@dataclass(frozen=True)
class Rule:
    tenant: int
    activity: int
    period: int
    version: int
    expected: int  # population supplied independently by the close-of-round record
    k: int
    mode: str
    budget: int  # one place per eligible member

    def __post_init__(self):
        numbers = (*self.scope, self.version, self.expected, self.k, self.budget)
        if not all(type(n) is int and 0 < n < 2**63 for n in numbers):
            raise ValueError("positive integers required")
        if self.expected >= 2**32 or self.k > MAX_CANDIDATES or self.mode not in ("fixed", "ties"):
            raise ValueError("unsupported cutoff rule")

    @property
    def scope(self):
        return self.tenant, self.activity, self.period

    @property
    def key(self):
        return f"closed:{self.tenant}:{self.activity}:{self.period}:v{self.version}"


@dataclass(frozen=True)
class Approval:
    rule: Rule
    candidates: tuple  # Include ALL cutoff ties, even for fixed seats.

    def payload(self):
        return json.dumps(["score-desc-id-desc-v1", astuple(self.rule), self.candidates],
                          separators=(",", ":"))

    def refresh(self, cmd):
        return preview(cmd, self.rule)

    def places(self):
        rows = self.candidates[:self.rule.k] if self.rule.mode == "fixed" else self.candidates
        if len(rows) > self.rule.budget:
            raise Rejected("over budget")
        result = []
        previous = None
        for seat, (member, score) in enumerate(rows, 1):
            if score != previous:
                rank = seat
            result.append((seat, member, score, rank))
            previous = score
        return tuple(result)


def preview(cmd, rule):
    raw = cmd("EVAL_RO", CUTOFF, "1", rule.key,
              str(rule.k), str(MAX_CANDIDATES), str(rule.expected))
    if raw == ["INCOMPLETE"]:
        raise Rejected("board size mismatch")
    if raw == ["TOO_MANY"]:
        raise Rejected("too many candidates")
    if not raw:
        raise Rejected("missing closed board")
    if not isinstance(raw, list) or len(raw) % 2 or len(raw) > MAX_CANDIDATES * 2:
        raise Rejected("invalid reply")
    scores = {}
    for member, score in zip(raw[::2], raw[1::2]):
        if (not isinstance(member, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", member)
                or int(member) >= 2**64 or member in scores):
            raise Rejected("invalid member")
        if (not isinstance(score, str) or not re.fullmatch(r"0|[1-9][0-9]{0,15}", score)
                or int(score) >= 2**53):
            raise Rejected("invalid score")
        scores[member] = int(score)
    ranked = sorted(scores.items(), key=lambda x: (x[1], int(x[0])), reverse=True)
    return Approval(rule, tuple(ranked))


def initialize(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE release (
                id INTEGER PRIMARY KEY,
                tenant INTEGER NOT NULL, activity INTEGER NOT NULL, period INTEGER NOT NULL,
                approved TEXT NOT NULL,
                UNIQUE (tenant, activity, period)
            );
            CREATE TABLE eligibility (
                release_id INTEGER NOT NULL REFERENCES release(id),
                seat INTEGER NOT NULL, member TEXT NOT NULL,
                score INTEGER NOT NULL, competition_rank INTEGER NOT NULL,
                PRIMARY KEY (release_id, member), UNIQUE (release_id, seat)
            );
        """)


def receipt(db, approved):
    row = db.execute("""SELECT id,approved FROM release
                        WHERE tenant=? AND activity=? AND period=?""", approved.rule.scope).fetchone()
    if not row:
        return None
    if row[1] != approved.payload():
        raise Rejected("round already settled differently")
    actual = tuple(db.execute("""SELECT seat,member,score,competition_rank FROM eligibility
                                 WHERE release_id=? ORDER BY seat""", (row[0],)))
    if actual != approved.places():
        raise Rejected("receipt mismatch")
    return row[0], actual


def confirm(path, cmd, approved, *, timeout=2, checkpoint=lambda stage: None):
    """The trusted approval is the decision. Never substitute a live ranking on retry."""
    with closing(sqlite3.connect(path, isolation_level=None, timeout=timeout)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        saved = receipt(db, approved)
        if saved:
            return saved
        places = approved.places()
        # No network I/O under the writer lock. The board version must already be closed.
        if approved.refresh(cmd).payload() != approved.payload():
            raise Rejected("preview changed")
        checkpoint("checked")
        db.execute("BEGIN IMMEDIATE")
        try:
            saved = receipt(db, approved)
            if saved:
                db.rollback()
                return saved
            key = db.execute("""INSERT INTO release(tenant,activity,period,approved)
                                VALUES (?,?,?,?)""", (*approved.rule.scope, approved.payload())).lastrowid
            for place in places:
                db.execute("INSERT INTO eligibility VALUES (?,?,?,?,?)", (key, *place))
                if place[0] == 1:
                    checkpoint("first")
            result = receipt(db, approved)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        checkpoint("committed")
        return result
