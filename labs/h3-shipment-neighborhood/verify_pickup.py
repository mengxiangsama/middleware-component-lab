"""Confirm pickup or return an entire claim, including competing local connections."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from dispatch import DEPOT, SCHEMA, Unavailable, candidates, claim, pickup, release
from verify_dispatch import connect
from verify_release import owners, rejected

LINES = [("A", 1), ("B", 1)]


def start(path):
    with connect(path) as db:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO pending VALUES(?,?,?,1,NULL)",
                       [(key, *DEPOT) for key, _ in LINES])
        assert claim(db, "batch", "Lin", candidates(db)) == "claimed"


def compete(path, actions):
    gate = Barrier(2, timeout=5)

    def attempt(action):
        with connect(path) as db:
            gate.wait()
            try:
                return action(db, "batch", "Lin")
            except Unavailable:
                return "blocked"

    with ThreadPoolExecutor(2) as pool:
        return sorted(pool.map(attempt, actions))


def verify(path, expected):
    with connect(path) as db:
        assert db.execute("SELECT * FROM disposition").fetchall() == [("batch", expected)]
        assert claim(db, "batch", "Lin", LINES) == expected
        rejected(pickup, db, "batch", "Wu")
        if expected == "picked_up":
            rejected(release, db, "batch", "Lin")
            assert pickup(db, "batch", "Lin") == "already_picked_up"
            assert not candidates(db)
            rejected(claim, db, "late", "Wu", LINES)
            assert owners(db) == [("A", 1, "batch"), ("B", 1, "batch")]
        else:
            assert candidates(db) == [("A", 2), ("B", 2)]
            assert claim(db, "next", "Wu", candidates(db)) == "claimed"
            rejected(pickup, db, "batch", "Lin")
            assert owners(db) == [("A", 2, "next"), ("B", 2, "next")]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def run(root):
    path = root / "changed.db"
    start(path)
    with connect(path) as db:
        rejected(pickup, db, "batch", "Wu")
        db.execute("UPDATE pending SET version=2 WHERE id='B'")
        rejected(pickup, db, "batch", "Lin")
        assert not db.execute("SELECT * FROM disposition").fetchall()
        assert not candidates(db)
    print("wrong rider and changed second shipment blocked; no terminal receipt")

    path = root / "duplicate.db"
    start(path)
    assert compete(path, [pickup, pickup]) == ["already_picked_up", "picked_up"]
    verify(path, "picked_up")
    path = root / "returned.db"
    start(path)
    with connect(path) as db:
        assert release(db, "batch", "Lin") == "released"
    verify(path, "released")
    print("duplicate pickup acknowledged once; late pickup kept new owner after return")

    for n in range(12):
        path = root / f"race-{n}.db"
        start(path)
        actions = [pickup, release] if n % 2 else [release, pickup]
        loser, winner = compete(path, actions)
        assert loser == "blocked" and winner in ("picked_up", "released")
        verify(path, winner)
    print("12 pickup vs return races; one terminal receipt each; no split batches")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        run(Path(tmp))
