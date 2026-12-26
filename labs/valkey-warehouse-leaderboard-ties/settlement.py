"""Bounded score journal, one closed round, one approval and one release.

Use a fresh database with setup(). Only the scoring service writes score_event.
The caller authenticates the reviewer and supplies the independent close watermark.
"""
from contextlib import closing, contextmanager
from dataclasses import astuple
import json
import re
import sqlite3

from award import Approval, MAX_CANDIDATES, Rejected, Rule, confirm, initialize, receipt
from filtered import FilteredApproval, from_manifests, prepare_filtered, roster
from score_tiers import GradedRule, TierApproval, TierRule
from arrival import POLICY as ARRIVAL, encode_arrival, from_journal


MAX_EVENTS = 1000
# A cache miss can be repaired from the sealed journal. Never overwrite a collision.
MATERIALIZE = """
if redis.call('EXISTS', KEYS[1]) == 0 then
    redis.call('ZADD', KEYS[1], unpack(ARGV))
    return 'built'
end
if redis.call('ZCARD', KEYS[1]) ~= #ARGV / 2 then return 'different' end
for i = 1, #ARGV, 2 do
    if redis.call('ZSCORE', KEYS[1], ARGV[i+1]) ~= ARGV[i] then return 'different' end
end
return 'same'
"""


# Ignore neither conflicts nor identical direct reimports. The service APIs handle
# exact retries before INSERT. REPLACE can delete a conflicting row without firing
# its DELETE trigger when recursive_triggers is off, even on another connection.
HISTORY_GUARDS = {
    "keep_score_event": """CREATE TRIGGER keep_score_event BEFORE INSERT ON score_event
        WHEN EXISTS (SELECT 1 FROM score_event
                     WHERE tenant=NEW.tenant AND activity=NEW.activity
                       AND period=NEW.period AND seq=NEW.seq)
        BEGIN SELECT RAISE(ABORT,'existing score sequence'); END""",
    "keep_sealed": """CREATE TRIGGER keep_sealed BEFORE INSERT ON sealed
        WHEN EXISTS (SELECT 1 FROM sealed
                     WHERE tenant=NEW.tenant AND activity=NEW.activity AND period=NEW.period)
        BEGIN SELECT RAISE(ABORT,'existing closure'); END""",
    "keep_decision": """CREATE TRIGGER keep_decision BEFORE INSERT ON decision
        WHEN EXISTS (SELECT 1 FROM decision
                     WHERE tenant=NEW.tenant AND activity=NEW.activity AND period=NEW.period)
          OR EXISTS (SELECT 1 FROM decision
                     WHERE tenant=NEW.tenant AND request=NEW.request)
        BEGIN SELECT RAISE(ABORT,'existing approval or request'); END""",
}


def setup(path):
    initialize(path)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            BEGIN;
            CREATE TABLE score_event (
                tenant INTEGER, activity INTEGER, period INTEGER, seq INTEGER,
                member TEXT NOT NULL, points INTEGER NOT NULL,
                PRIMARY KEY(tenant,activity,period,seq)
            ) WITHOUT ROWID;
            CREATE TABLE sealed (
                tenant INTEGER, activity INTEGER, period INTEGER,
                rule TEXT NOT NULL, through_seq INTEGER NOT NULL, scores TEXT NOT NULL,
                PRIMARY KEY(tenant,activity,period)
            ) WITHOUT ROWID;
            CREATE TABLE decision (
                tenant INTEGER, activity INTEGER, period INTEGER,
                request TEXT NOT NULL, reviewer TEXT NOT NULL, approved TEXT NOT NULL,
                PRIMARY KEY(tenant,activity,period), UNIQUE(tenant,request),
                FOREIGN KEY(tenant,activity,period) REFERENCES sealed
            ) WITHOUT ROWID;
            CREATE TRIGGER require_decision BEFORE INSERT ON release
            WHEN NOT EXISTS (
                SELECT 1 FROM decision WHERE tenant=NEW.tenant AND activity=NEW.activity
                  AND period=NEW.period AND approved=NEW.approved
            ) BEGIN SELECT RAISE(ABORT,'approval required'); END;
            CREATE TRIGGER prevent_late_score BEFORE INSERT ON score_event
            WHEN EXISTS (
                SELECT 1 FROM sealed WHERE tenant=NEW.tenant AND activity=NEW.activity
                  AND period=NEW.period
            ) BEGIN SELECT RAISE(ABORT,'round closed'); END;
        """)
        for table in ("score_event", "sealed", "decision"):
            for op in ("UPDATE", "DELETE"):
                db.execute(f"""CREATE TRIGGER fixed_{table}_{op} BEFORE {op} ON {table}
                               BEGIN SELECT RAISE(ABORT,'immutable'); END""")
        for ddl in HISTORY_GUARDS.values():
            db.execute(ddl)
        db.commit()


def require_history_guards(db):
    """Older databases must be reconciled before processing resumes."""
    rows = db.execute("""SELECT name,sql FROM sqlite_master WHERE type='trigger'
                         AND name IN ('keep_score_event','keep_sealed','keep_decision')""")
    if dict(rows) != HISTORY_GUARDS:
        raise Rejected("history upgrade required")


@contextmanager
def write(path, timeout=2):
    """Serialize scoring, sealing and approval. Busy errors go to the caller."""
    with closing(sqlite3.connect(path, isolation_level=None, timeout=timeout)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        with db:
            require_history_guards(db)
            yield db


def encode(rule):
    return json.dumps(astuple(rule), separators=(",", ":"))


def closed(db, scope):
    return db.execute("""SELECT rule,through_seq,scores FROM sealed
                         WHERE tenant=? AND activity=? AND period=?""", scope).fetchone()


def score(db, scope, seq, member, points):
    """Use inside write(). Each upstream sequence identifies one positive increment."""
    if not db.in_transaction:
        raise ValueError("write transaction required")
    if (len(scope) != 3 or not all(type(x) is int and 0 < x < 2**63 for x in scope)
            or type(seq) is not int or not 0 < seq <= MAX_EVENTS
            or type(member) is not int or not 0 < member < 2**64
            or type(points) is not int or not 0 < points < 2**53):
        raise ValueError("invalid score event")
    old = db.execute("""SELECT member,points FROM score_event
                        WHERE tenant=? AND activity=? AND period=? AND seq=?""", (*scope, seq)).fetchone()
    if old:
        if old != (str(member), points):
            raise Rejected("sequence conflict")
        return "replay"
    if closed(db, scope):
        raise Rejected("round closed")
    db.execute("INSERT INTO score_event VALUES(?,?,?,?,?,?)", (*scope, seq, str(member), points))
    return "recorded"


def seal(db, rule, through):
    """Full-board rounds retain their original on-disk format."""
    return _seal(db, rule, through, encode(rule))


def tier_policy(rule):
    if not isinstance(rule, TierRule):
        raise ValueError("tier rule required")
    return json.dumps({"type": rule.policy, "rule": astuple(rule)},
                      separators=(",", ":"))


def seal_tiers(db, rule, through):
    return _seal(db, rule, through, tier_policy(rule))


def seal_arrival(db, rule, through):
    """All members compete. The trusted scoring sequence breaks ties for fixed seats."""
    return _seal(db, rule, through, encode_arrival(rule))


def encode_filtered(rule, minimum, eligible):
    return json.dumps({"type": "roster-v1", "rule": astuple(rule), "minimum": minimum,
                       "eligible": roster(minimum, eligible)}, separators=(",", ":"))


def seal_filtered(db, rule, through, minimum, eligible):
    """The trusted roster and the complete score journal close in one transaction."""
    return _seal(db, rule, through, encode_filtered(rule, minimum, eligible))


def _seal(db, rule, through, policy):
    """Use inside write(). A gap, extra event or incomplete population stops closure."""
    if not db.in_transaction:
        raise ValueError("write transaction required")
    if type(through) is not int or not 0 < through <= MAX_EVENTS:
        raise ValueError("invalid final sequence")
    old = closed(db, rule.scope)
    if old:
        if old[:2] != (policy, through):
            raise Rejected("different closure")
        return "replay"
    # Drain this bounded read before rejecting a gap. Keeping a live cursor on the
    # exception traceback can otherwise block the next writer at COMMIT.
    events = db.execute("""SELECT seq,member,points FROM score_event
                           WHERE tenant=? AND activity=? AND period=? ORDER BY seq LIMIT ?""",
                        (*rule.scope, MAX_EVENTS + 1)).fetchall()
    scores = {}
    count = 0
    for count, (seq, member, points) in enumerate(events, 1):
        if seq != count or seq > through:
            raise Rejected("sequence mismatch")
        scores[member] = scores.get(member, 0) + points
        if scores[member] >= 2**53:
            raise Rejected("score overflow")
    if count != through:
        raise Rejected("sequence mismatch")
    if len(scores) != rule.expected or len(scores) > MAX_CANDIDATES:
        raise Rejected("population mismatch")
    rows = sorted(scores.items(), key=lambda x: (x[1], int(x[0])), reverse=True)
    db.execute("INSERT INTO sealed VALUES(?,?,?,?,?,?)",
               (*rule.scope, policy, through, json.dumps(rows, separators=(",", ":"))))
    return "sealed"


def frozen(db, scope):
    require_history_guards(db)
    row = closed(db, scope)
    if not row:
        raise Rejected("not sealed")
    policy = json.loads(row[0])
    scores = tuple(tuple(pair) for pair in json.loads(row[2]))
    if isinstance(policy, dict):
        if policy.get("type") in (TierRule.policy, GradedRule.policy):
            fields = policy["rule"]
            if policy["type"] == GradedRule.policy:
                if len(fields) != 9 or not isinstance(fields[7], list):
                    raise Rejected("invalid tier schedule")
                rule = GradedRule(*fields[:7], tuple(fields[7]), fields[8])
            else:
                rule = TierRule(*fields)
            if (rule.scope != scope or tier_policy(rule) != row[0]
                    or len(scores) != rule.expected or not 1 <= row[1] <= MAX_EVENTS):
                raise Rejected("invalid tier snapshot")
            return TierApproval(rule, scores), scores
        if policy.get("type") == ARRIVAL:
            if set(policy) != {"type", "rule"} or not 1 <= row[1] <= MAX_EVENTS:
                raise Rejected("invalid arrival policy")
            events = db.execute("""SELECT seq,member,points FROM score_event
                                   WHERE tenant=? AND activity=? AND period=? ORDER BY seq LIMIT ?""",
                                (*scope, MAX_EVENTS + 1)).fetchall()
            return from_journal(scope, policy, row[0], row[1], scores, events), scores
        if (set(policy) != {"type", "rule", "minimum", "eligible"}
                or policy["type"] != "roster-v1"):
            raise Rejected("invalid roster policy")
        rule = Rule(*policy["rule"])
        approved = from_manifests(rule, policy["minimum"], scores, policy["eligible"])
        if rule.scope != scope or encode_filtered(rule, approved.minimum, approved.eligible) != row[0]:
            raise Rejected("invalid roster snapshot")
        return approved, scores
    if not isinstance(policy, list):
        raise Rejected("invalid round policy")
    rule = Rule(*policy)
    if rule.scope != scope or len(scores) != rule.expected:
        raise Rejected("invalid snapshot")
    floor = scores[min(len(scores), rule.k) - 1][1]
    approved = Approval(rule, tuple(pair for pair in scores if pair[1] >= floor))
    return approved, scores


def prepare(path, cmd, scope):
    with closing(sqlite3.connect(path)) as db:
        expected, scores = frozen(db, scope)
    if isinstance(expected, FilteredApproval):
        return prepare_filtered(cmd, expected)
    args = [value for member, total in scores for value in (str(total), member)]
    state = cmd("EVAL", MATERIALIZE, "1", expected.rule.key, *args)
    if state not in ("same", "built"):
        raise Rejected("cache differs")
    actual = expected.refresh(cmd)
    if actual.payload() != expected.payload():
        raise Rejected("cutoff differs")
    return actual


def approve(path, reviewed, request, reviewer):
    """Persist the reviewed proposal, never substitute a later preview."""
    if not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", x)
               for x in (request, reviewer)):
        raise ValueError("approval identity required")
    scope = reviewed.rule.scope
    with write(path) as db:
        expected, _ = frozen(db, scope)
        if expected.payload() != reviewed.payload():
            raise Rejected("decision differs")
        expected.places()  # enforce budget before accepting the decision
        prior = db.execute("""SELECT activity,period,request,reviewer,approved FROM decision
                              WHERE tenant=? AND ((activity=? AND period=?) OR request=?)""",
                           (*scope, request)).fetchall()
        if prior:
            if prior != [(*scope[1:], request, reviewer, expected.payload())]:
                raise Rejected("approval conflict")
            return "replay"
        db.execute("INSERT INTO decision VALUES(?,?,?,?,?,?)",
                   (*scope, request, reviewer, expected.payload()))
        return "approved"


def publish(path, cmd, scope, request, *, checkpoint=lambda stage: None):
    """Resume with identifiers alone, without trusting a caller-supplied list."""
    with closing(sqlite3.connect(path)) as db:
        expected, _ = frozen(db, scope)
        row = db.execute("""SELECT request,approved FROM decision
                            WHERE tenant=? AND activity=? AND period=?""", scope).fetchone()
        if row != (request, expected.payload()):
            raise Rejected("approval required")
        saved = receipt(db, expected)
        if saved:
            return saved
    prepare(path, cmd, scope)
    return confirm(path, cmd, expected, checkpoint=checkpoint)
