"""Race two local riders on overlapping, versioned sets of shipments."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import h3

from dispatch import DEPOT, SCHEMA, Unavailable, candidates, claim


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=4)
    db.execute("PRAGMA foreign_keys=ON")
    return closing(db)


def verify(path):
    gate = Barrier(2, timeout=5)

    def race(name):
        with connect(path) as db:
            offered = dict(candidates(db))
            assert offered == {"A": 1, "B": 1, "Z": 1}
            lines = [(key, offered[key]) for key in (name, "Z")]
            gate.wait()
            try:
                return claim(db, "req-" + name, name, lines)
            except Unavailable:
                return "lost"

    with connect(path) as db:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO pending VALUES(?,?,?,1,NULL)", [
            ("A", *DEPOT), ("B", *DEPOT), ("Z", 31.2359119, 121.4688244), ("far", 32, 121)])
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(race, "AB"))
    assert sorted(results) == ["claimed", "lost"]
    winner = "AB"[results.index("claimed")]
    loser = "AB"[results.index("lost")]
    request = "req-" + winner
    with connect(path) as db:
        assert dict(db.execute("SELECT id, claimed_by FROM pending WHERE claimed_by IS NOT NULL")) == {
            winner: request, "Z": request}
        assert candidates(db) == [(loser, 1)]
        assert claim(db, request, winner, [("Z", 1), (winner, 1)]) == "replay"
        print("overlap: 1 winner, 2 assigned, losing batch rolled back; reopened replay")
        db.execute("UPDATE pending SET version=2 WHERE id=?", (loser,))
        for args, error in [
            ((request, loser, [(winner, 1), ("Z", 1)]), ValueError),
            ((request, winner, [(winner, 1)]), ValueError),
            (("retry", loser, [(loser, 1)]), Unavailable),
            (("far", loser, [(loser, 2), ("far", 1)]), Unavailable),
        ]:
            try:
                claim(db, *args)
            except error:
                assert not db.in_transaction
            else:
                raise AssertionError("invalid batch accepted")
        assert db.execute("SELECT count(*) FROM receipt").fetchone() == (1,)
        assert candidates(db) == [(loser, 2)]
        assert claim(db, "fresh", loser, candidates(db)) == "claimed"
        assert candidates(db) == []
        assert db.execute("SELECT count(*) FROM receipt").fetchone() == (2,)
        assert db.execute("SELECT id FROM pending WHERE claimed_by IS NULL").fetchall() == [("far",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        print("changed request, stale version and far point rejected; refreshed=1; receipts=2")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        verify(Path(tmp) / "dispatch.db")
    print(sqlite3.sqlite_version, h3.versions())
