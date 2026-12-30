"""Two connections, one depot, stale offers across a return and address corrections."""
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from dispatch import DEPOT, SCHEMA, Unavailable, candidates, claim, release
from dispatch_preview import DispatchPreview
from verify_dispatch import connect
from verify_release import owners, rejected


def verify(path):
    with connect(path) as reader, connect(path) as writer:
        writer.executescript(SCHEMA)
        writer.executemany("INSERT INTO pending VALUES(?,?,?,1,NULL)",
                           [(key, *DEPOT) for key in ("A", "B")])
        first = DispatchPreview(reader)
        old = first.offer()
        assert old == candidates(reader) == [("A", 1), ("B", 1)]
        assert claim(writer, "other", "Li", old[1:]) == "claimed"
        rejected(claim, reader, "busy", "Wu", old)
        hidden = DispatchPreview(reader, first)
        assert hidden.offer() == candidates(reader) == old[:1]
        assert release(writer, "other", "Li") == "released"

        # One reader missed the entire claim/return cycle.
        returned = DispatchPreview(reader, first)
        assert returned.offer() == DispatchPreview(reader, hidden).offer() == candidates(reader)
        assert returned.offer() == [("A", 1), ("B", 2)]
        assert first.offer() == old
        rejected(claim, reader, "stale", "Wu", old)
        assert owners(writer) == [("A", 1, None), ("B", 2, None)]
        writer.execute("UPDATE pending SET lat=32, version=3 WHERE id='B'")
        away = DispatchPreview(reader, returned)
        assert away.offer() == candidates(reader) == old[:1]
        rejected(claim, reader, "far", "Wu", returned.offer())
        writer.execute("UPDATE pending SET lat=?, version=4 WHERE id='B'", (DEPOT[0],))
        fresh = DispatchPreview(reader, away)
        assert fresh.offer() == candidates(reader) == [("A", 1), ("B", 4)]
        rejected(claim, reader, "moved", "Wu", returned.offer())
        assert writer.execute("SELECT request FROM receipt").fetchall() == [("other",)]
        assert claim(reader, "new", "Wu", fresh.offer()) == "claimed"
        assert claim(reader, "new", "Wu", fresh.offer()) == "replay"
        assert owners(writer) == [("A", 1, "new"), ("B", 4, "new")]
        assert DispatchPreview(reader, fresh).offer() == candidates(reader) == []
        print("return B:1->2 same point, stale batch rejected, A free")
        print("move out/in B:3->4, four conflicts rolled back, A:1+B:4 claimed, replay OK")
        print("SQLite", sqlite3.sqlite_version)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory() as folder:
        verify(Path(folder) / "dispatch.db")
