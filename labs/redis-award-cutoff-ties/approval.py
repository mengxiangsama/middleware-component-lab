"""One durable review receipt per campaign round. No reward delivery."""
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


def lookup(db, round_id):
    return db.execute("SELECT request, reviewer, payload FROM approval WHERE round_id=?",
                      (round_id,)).fetchone()


def receipt(path, round_id):
    with closing(sqlite3.connect(path)) as db:
        return lookup(db, round_id)


def approve(path, redis, *, round_id, key, request, reviewer, frozen, reviewed,
            seats, budget, page_size):
    """Trusted closure supplies the complete member->points mapping and policy."""
    if not all(isinstance(x, str) and x.strip() for x in (round_id, key, request, reviewer)):
        raise ValueError("missing identity")
    if not frozen or any(not isinstance(m, str) or not m or type(s) is not int
                         or not 0 <= s < 2**53 for m, s in frozen.items()):
        raise ValueError("invalid frozen scores")
    if any(type(n) is not int or n <= 0 for n in (seats, budget, page_size)):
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
    if len(expected) > budget or expected != reviewed:
        raise ValueError("review mismatch")
    payload = json.dumps(dict(policy="ties-v1", key=key, seats=seats, budget=budget,
                              scores=scores, winners=expected), separators=(",", ":"))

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
            data = json.loads(approved[2])
            if (data["policy"] != "ties-v1"
                    or not 0 < len(data["winners"]) <= data["budget"]):
                raise ValueError("invalid decision")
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
