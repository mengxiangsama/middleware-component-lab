"""Resume approved points from a published round. The wallet owns its ledger and balance."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from psycopg.pq import TransactionStatus

from arrival import ArrivalApproval, POLICY as ARRIVAL
from award import Rejected, receipt
from filtered import FilteredApproval
from score_tiers import GradedRule, TierApproval
from settlement import frozen


POINTS = 100  # One immutable promotion policy for this example, not the ranking score.
SCHEMA = """
CREATE TABLE prize_account (
    tenant bigint, member text, balance bigint NOT NULL DEFAULT 0 CHECK (balance >= 0),
    PRIMARY KEY (tenant, member)
);
CREATE TABLE prize_round (
    tenant bigint, activity bigint, period bigint, manifest text NOT NULL,
    PRIMARY KEY (tenant, activity, period)
);
CREATE TABLE prize_credit (
    tenant bigint, activity bigint, period bigint, member text,
    seat int NOT NULL, competition_rank int NOT NULL, points int NOT NULL CHECK (points > 0),
    PRIMARY KEY (tenant, activity, period, member),
    UNIQUE (tenant, activity, period, seat),
    FOREIGN KEY (tenant, activity, period) REFERENCES prize_round
);
"""
ROUND = "tenant=%s AND activity=%s AND period=%s"


def released(path, scope, request):
    """One read-only SQLite snapshot. Never create missing qualifications here."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        approved, _ = frozen(db, scope)
        row = db.execute("""SELECT request,approved FROM decision
                            WHERE tenant=? AND activity=? AND period=?""", scope).fetchone()
        if row != (request, approved.payload()):
            raise Rejected("approval required")
        published = receipt(db, approved)
        if not published:
            raise Rejected("not published")
        prizes = {member: (seat, rank, POINTS) for seat, member, _, rank in published[1]}
        schedule = POINTS
        identity = approved.payload()
        if isinstance(approved, FilteredApproval):
            # Pin the whole decision without copying non-winners into the wallet.
            identity = "roster-v1:" + sha256(identity.encode()).hexdigest()
        elif isinstance(approved, TierApproval):
            identity = approved.rule.policy + ":" + sha256(identity.encode()).hexdigest()
            if isinstance(approved.rule, GradedRule):
                schedule = approved.rule.points
                amounts = approved.rule.amounts(published[1])
                prizes = {member: (seat, rank, amounts[member])
                          for seat, member, _, rank in published[1]}
        elif isinstance(approved, ArrivalApproval):
            # Retain the decision identity without copying the full roster into the wallet.
            identity = ARRIVAL + ":" + sha256(identity.encode()).hexdigest()
        manifest = json.dumps([request, identity, schedule], separators=(",", ":"))
        return manifest, prizes


def audit(db, scope, prizes):
    """Caller uses a stable snapshot. These zero-opening accounts only hold award points."""
    rows = db.execute("SELECT member,seat,competition_rank,points FROM prize_credit WHERE " + ROUND,
                      scope).fetchall()
    for member, seat, rank, points in rows:
        if prizes.get(member) != (seat, rank, points):
            raise Rejected("unexpected credit")
    # A missing credit with money still in the account must not trigger a second payment.
    discrepancy = db.execute("""
        WITH totals AS (
            SELECT tenant,member,SUM(points) AS posted FROM prize_credit
            WHERE tenant=%s GROUP BY tenant,member
        )
        SELECT member FROM prize_account FULL JOIN totals USING (tenant,member)
        WHERE tenant=%s AND balance IS DISTINCT FROM COALESCE(posted,0) LIMIT 1
    """, (scope[0], scope[0])).fetchone()
    if discrepancy:
        raise Rejected("balance mismatch")
    paid = {row[0] for row in rows}
    return [member for member in prizes if member not in paid]


def pay_round(path, db, scope, request, *, checkpoint=lambda stage, member: None):
    """Use a dedicated, idle psycopg autocommit connection. Retry the same identifiers."""
    if not db.autocommit or db.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("independent commits required")
    if (not isinstance(scope, tuple) or len(scope) != 3
            or not all(type(n) is int and 0 < n < 2**63 for n in scope)):
        raise ValueError("tenant, activity and period required")
    manifest, prizes = released(path, scope, request)
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        db.execute("""INSERT INTO prize_round VALUES (%s,%s,%s,%s)
                      ON CONFLICT DO NOTHING""", (*scope, manifest))
        pinned = db.execute("SELECT manifest FROM prize_round WHERE " + ROUND, scope).fetchone()
        if pinned != (manifest,):
            raise Rejected("different payout plan")

    def missing():
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            return audit(db, scope, prizes)

    pending = missing()
    inserted = 0
    for member in pending:
        checkpoint("before", member)
        key = (*scope, member)
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            # A conflicting member OR an already occupied seat requires verification.
            created = db.execute("""
                INSERT INTO prize_credit VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT DO NOTHING RETURNING member
            """, (*key, *prizes[member])).fetchone()
            if created:
                checkpoint("ledger", member)
                changed = db.execute("""UPDATE prize_account SET balance=balance+%s
                                        WHERE tenant=%s AND member=%s RETURNING balance""",
                                     (prizes[member][2], scope[0], member)).fetchone()
                if not changed:
                    raise Rejected("missing account")
                checkpoint("balance", member)
                inserted += 1
            else:
                # A competing writer may have committed after the INSERT snapshot.
                saved = db.execute("SELECT seat,competition_rank,points FROM prize_credit WHERE "
                                   + ROUND + " AND member=%s", key).fetchone()
                if saved != prizes[member]:
                    raise Rejected("conflicting credit")
        checkpoint("committed", member)
    if missing():
        raise Rejected("incomplete payout")
    return inserted, len(prizes)
