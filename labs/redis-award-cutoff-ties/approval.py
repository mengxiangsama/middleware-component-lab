"""One durable review receipt per campaign round. Optional local points ledger."""
from contextlib import closing
import json
import sqlite3

from cutoff import preview


def initialize(path):
    with closing(sqlite3.connect(path)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS approval(
            round_id TEXT PRIMARY KEY NOT NULL,
            request TEXT NOT NULL UNIQUE,
            reviewer TEXT NOT NULL,
            payload TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS publication(
            round_id TEXT PRIMARY KEY NOT NULL REFERENCES approval(round_id),
            request TEXT NOT NULL UNIQUE,
            reviewer TEXT NOT NULL,
            payload TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS eligibility(
            round_id TEXT NOT NULL REFERENCES publication(round_id),
            seat INTEGER NOT NULL,
            member TEXT NOT NULL,
            rank INTEGER NOT NULL,
            PRIMARY KEY(round_id, seat), UNIQUE(round_id, member))""")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS payout(
                round_id TEXT PRIMARY KEY NOT NULL REFERENCES publication(round_id),
                request TEXT NOT NULL UNIQUE);
            CREATE TABLE IF NOT EXISTS credit(
                round_id TEXT NOT NULL REFERENCES payout(round_id),
                seat INTEGER NOT NULL,
                member TEXT NOT NULL,
                points INTEGER NOT NULL CHECK(points=100),
                PRIMARY KEY(round_id, member), UNIQUE(round_id, seat));
            CREATE TRIGGER IF NOT EXISTS credit_no_update BEFORE UPDATE ON credit
            BEGIN SELECT RAISE(ABORT, 'immutable credit'); END;
            CREATE TRIGGER IF NOT EXISTS credit_no_delete BEFORE DELETE ON credit
            BEGIN SELECT RAISE(ABORT, 'immutable credit'); END;
            CREATE VIEW IF NOT EXISTS earned AS
                SELECT member, sum(points) AS total FROM credit GROUP BY member;
        """)


def lookup(db, round_id):
    return db.execute("SELECT request, reviewer, payload FROM approval WHERE round_id=?",
                      (round_id,)).fetchone()


def receipt(path, round_id):
    with closing(sqlite3.connect(path)) as db:
        return lookup(db, round_id)


def standings(frozen, seats, budget):
    if not frozen or any(not isinstance(m, str) or not m or type(s) is not int
                         or not 0 <= s < 2**53 for m, s in frozen.items()):
        raise ValueError("invalid frozen scores")
    if any(type(n) is not int or n <= 0 for n in (seats, budget)):
        raise ValueError("invalid limits")

    scores = sorted(frozen.items(), key=lambda row: (row[1], row[0]), reverse=True)
    floor = scores[min(len(scores), seats) - 1][1]
    expected = []
    previous = None
    for position, (member, points) in enumerate(scores, 1):
        if points < floor:
            break
        if points != previous:
            rank = position
            previous = points
        expected.append((member, rank))
    return scores, expected


def checked_decision(payload):
    """Recompute the complete tied group even when all derived copies agree."""
    try:
        data = json.loads(payload)
        if data["policy"] != "ties-v1":
            raise ValueError
        scores, winners = standings(dict(data["scores"]), data["seats"], data["budget"])
        if len(winners) > data["budget"]:
            raise ValueError
        # Compare JSON types too: Python equality alone treats True as rank 1.
        if (json.dumps(scores) != json.dumps(data["scores"])
                or json.dumps(winners) != json.dumps(data["winners"])):
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("invalid frozen decision") from exc
    return data


def approve(path, redis, *, round_id, key, request, reviewer, frozen, reviewed,
            seats, budget, page_size, local_points=False):
    """Trusted closure supplies the complete member->points mapping and policy."""
    if not all(isinstance(x, str) and x.strip() for x in (round_id, key, request, reviewer)):
        raise ValueError("missing identity")
    if type(page_size) is not int or page_size <= 0:
        raise ValueError("invalid limits")
    scores, expected = standings(frozen, seats, budget)
    if len(expected) > budget or expected != reviewed:
        raise ValueError("review mismatch")
    if type(local_points) is not bool:
        raise ValueError("explicit points policy required")
    decision = dict(policy="ties-v1", key=key, seats=seats, budget=budget,
                    scores=scores, winners=expected)
    if local_points:
        decision["reward"] = "local-100-v1"
    payload = json.dumps(decision, separators=(",", ":"))

    def replay(db):
        prior = lookup(db, round_id)
        if prior is None:
            return False
        if prior != (request, reviewer, payload):
            raise ValueError("decision conflict")
        return True

    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        if replay(db):
            return "replay"
        # Never hold the local writer lock during network I/O.
        actual = preview(redis, key, expected=len(scores), seats=seats,
                         budget=budget, page_size=page_size)
        if actual != expected:
            raise ValueError("candidate mismatch")
        for start in range(0, len(scores), page_size):
            stop = min(start + page_size, len(scores))
            rows = redis("ZRANGE", key, str(start), str(stop - 1), "REV", "WITHSCORES")
            if rows != [list(pair) for pair in scores[start:stop]]:
                raise ValueError("score mismatch")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if replay(db):
                return "replay"
            db.execute("INSERT INTO approval VALUES(?,?,?,?)",
                       (round_id, request, reviewer, payload))
        return "approved"


def publish(path, round_id, request, *, after_seat=None):
    """Publish a trusted local approval atomically. The hook is for crash tests only."""
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            approved = lookup(db, round_id)
            if approved is None or approved[0] != request:
                raise ValueError("matching approval required")
            data = checked_decision(approved[2])
            expected = [(seat, member, rank)
                        for seat, (member, rank) in enumerate(data["winners"], 1)]
            saved = db.execute("""SELECT request, reviewer, payload FROM publication
                                  WHERE round_id=?""", (round_id,)).fetchone()

            def rows():
                return db.execute("""SELECT seat, member, rank FROM eligibility
                                     WHERE round_id=? ORDER BY seat""", (round_id,)).fetchall()

            prior = rows()
            if saved is not None or prior:
                if saved != approved or prior != expected:
                    raise ValueError("publication mismatch")
                return "replay"
            db.execute("INSERT INTO publication VALUES(?,?,?,?)", (round_id, *approved))
            for seat, member, rank in expected:
                db.execute("INSERT INTO eligibility VALUES(?,?,?,?)",
                           (round_id, seat, member, rank))
                if after_seat is not None:
                    after_seat(seat)
            if rows() != expected:
                raise ValueError("incomplete publication")
        return "published"


def pay(path, round_id, request, *, after_credit=None):
    """Local-only mode: assumes the approval store is authoritative."""
    return _pay(path, round_id, request, None, after_credit)


def pay_from_archive(path, round_id, request, archive, *, after_credit=None):
    """Require a separately retained v1 approval, including on replay."""
    if type(archive) is not bytes or not archive:
        raise ValueError("approval archive required")
    return _pay(path, round_id, request, archive, after_credit)


def _pay(path, round_id, request, archive, after_credit):
    """One local points domain per database. Earned totals derive from postings."""
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            approved = lookup(db, round_id)
            published = db.execute("""SELECT request, reviewer, payload FROM publication
                                      WHERE round_id=?""", (round_id,)).fetchone()
            if not approved or approved != published or approved[0] != request:
                raise ValueError("matching publication required")
            data = checked_decision(approved[2])
            if archive is not None:
                envelope = ["award-v1", round_id, *approved[:2], data]
                local = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode()
                if local != archive:
                    raise ValueError("approval archive mismatch")
            if data.get("reward") != "local-100-v1":
                raise ValueError("points not approved")
            expected = [(seat, m, rank) for seat, (m, rank) in enumerate(data["winners"], 1)]
            actual = db.execute("""SELECT seat, member, rank FROM eligibility
                                   WHERE round_id=? ORDER BY seat""", (round_id,)).fetchall()
            if not expected or actual != expected or len(actual) > data["budget"]:
                raise ValueError("eligibility mismatch")
            target = [(seat, member, 100) for seat, member, _ in expected]

            def credits():
                return db.execute("""SELECT seat, member, points FROM credit
                                     WHERE round_id=? ORDER BY seat""", (round_id,)).fetchall()

            marker = db.execute("SELECT request FROM payout WHERE round_id=?", (round_id,)).fetchone()
            prior = credits()
            if marker or prior:
                if marker != (request,) or prior != target:
                    raise ValueError("credit mismatch")
                return "replay"
            db.execute("INSERT INTO payout VALUES(?,?)", (round_id, request))
            for seat, member, points in target:
                db.execute("INSERT INTO credit VALUES(?,?,?,?)", (round_id, seat, member, points))
                if after_credit:
                    after_credit(seat)
            if credits() != target:
                raise ValueError("incomplete credits")
        return "paid"
