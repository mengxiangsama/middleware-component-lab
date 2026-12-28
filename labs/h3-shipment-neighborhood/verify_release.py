"""Exercise whole-batch returns, stale selections and late retries in a local SQLite file."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from dispatch import DEPOT, SCHEMA, Unavailable, candidates, claim, release
from verify_dispatch import connect


def rejected(fn, *args):
    try:
        fn(*args)
    except Unavailable:
        return
    raise AssertionError("operation unexpectedly succeeded")


def owners(db):
    return db.execute("SELECT id, version, claimed_by FROM pending ORDER BY id").fetchall()


def verify(path):
    with connect(path) as db:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO pending VALUES(?,?,?,1,NULL)",
                       [(key, *DEPOT) for key in ("A", "B")])
        old = candidates(db)
        assert old == [("A", 1), ("B", 1)]
        assert claim(db, "first", "Lin", old) == "claimed"
        rejected(release, db, "first", "Wu")
        rejected(release, db, "unknown", "Lin")

        # Inject a conflicting second row. The update of A must roll back too.
        db.execute("UPDATE pending SET version=2 WHERE id='B'")
        rejected(release, db, "first", "Lin")
        assert owners(db) == [("A", 1, "first"), ("B", 2, "first")]
        assert not db.execute("SELECT * FROM released").fetchall()
        print("wrong rider and unknown request rejected; version conflict kept both assigned")
        # Restore the test fixture only.
        db.execute("UPDATE pending SET version=1 WHERE id='B'")

    gate = Barrier(2, timeout=5)

    def retry(_):
        with connect(path) as db:
            gate.wait()
            return release(db, "first", "Lin")

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(retry, range(2))) == ["released", "released"]
    with connect(path) as db:
        fresh = candidates(db)
        assert fresh == [("A", 2), ("B", 2)]
        rejected(claim, db, "stale", "Wu", old)
        assert candidates(db) == fresh
        assert claim(db, "second", "Wu", fresh) == "claimed"
        print("two releases, one version bump per shipment; stale selection rejected")

    with connect(path) as db:
        assert release(db, "first", "Lin") == "released"
        assert claim(db, "first", "Lin", old) == "released"
        assert claim(db, "second", "Wu", fresh) == "replay"
        assert owners(db) == [("A", 2, "second"), ("B", 2, "second")]
        assert not candidates(db)
        assert db.execute("SELECT * FROM released").fetchall() == [("first",)]
        assert db.execute("SELECT count(*) FROM receipt").fetchone() == (2,)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        print("old claim=released; late return kept second owner on A and B; receipts=2")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        verify(Path(tmp) / "dispatch.db")
