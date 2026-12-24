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
