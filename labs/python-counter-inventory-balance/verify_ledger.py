from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier

from ledger import DisputedScan, accept, connect, initialize, review
from verify import count, differences


def fails(error, fn, *args):
    try:
        fn(*args)
    except error as exc:
        return exc
    raise AssertionError(f"expected {error.__name__}")


def verify(path):
    initialize(path)
    expected = [("east", "001", 2)]
    scan = ("day1", "e1", "east", "001", 1)
    assert differences(count(expected), count([scan[2:]] * 2)) == []
    gate = Barrier(2, timeout=5)

    def send(_):
        gate.wait()
        return accept(path, *scan)

    with ThreadPoolExecutor(2) as writers:
        assert sorted(writers.map(send, range(2))) == ["accepted", "replay"]
    initialize(path)
    assert accept(path, *scan) == "replay"
    assert review(path, "day1", expected) == [("east", "001", -1)]
    print("raw replay hides shortage; concurrent accepted=1 replay=1; reopened east 001 -1")

    with closing(connect(path)) as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        try:
            accept(path, "day1", "e2", "west", "001", 1, timeout=0)
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
        else:
            raise AssertionError("write unexpectedly succeeded")
        blocker.rollback()
    assert review(path, "day1", expected) == [("east", "001", -1)]
    assert accept(path, "day1", "e2", "west", "001", 1) == "accepted"
    assert review(path, "day1", expected) == [("east", "001", -1), ("west", "001", 1)]
    print("busy left no row; retry: east -1 west +1")

    for payload in [("west", "001", 1), ("east", "1", 1), ("east", "001", 2)]:
        assert accept(path, "day1", "e1", *payload) == "conflict"
    assert accept(path, *scan) == "conflict"
    assert fails(DisputedScan, review, path, "day1", expected).args == ("day1", "e1")
    with closing(connect(path)) as db:
        assert db.execute("SELECT count(*) FROM scans WHERE event='e1'").fetchone() == (4,)
    for event in ("e1", "e2"):
        assert accept(path, "day2", event, "east", "001", 1) == "accepted"
    assert review(path, "day2", expected) == []
    print("day1 e1: 4 variants, review blocked; day2: two distinct scans balanced")

    for units in (True, 0, -1, 2**63):
        fails(ValueError, accept, path, *scan[:-1], units)
    for key in (1, " ", None):
        fails(ValueError, accept, path, "day2", "e3", "east", key, 1)
        fails(ValueError, review, path, "day2", [("east", key, 2)])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    print("SQLite", sqlite3.sqlite_version)
    with TemporaryDirectory() as tmp:
        verify(Path(tmp) / "stocktake.db")
