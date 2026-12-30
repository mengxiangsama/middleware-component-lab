"""Exercise real writer and reader contention in rollback journal mode."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from verify import SCHEMA, connect, outcome
from verify_callback import REVIEW, apply, deliver_snapshot

SCAN = ("000021", 2, "scanned")


def verify(db):
    with closing(connect(db)) as blocker:
        assert blocker.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        blocker.executescript(SCHEMA + REVIEW)
        initial = outcome(db)
        blocker.execute("BEGIN IMMEDIATE")
        delays = []
        try:
            deliver_snapshot(db, *SCAN, pause=delays.append)
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
        else:
            raise AssertionError("must propagate exhaustion to the caller")
        assert delays == [0.01, 0.02] and outcome(db) == initial
        blocker.rollback()
        print("writer busy: 3 attempts exhausted, still accepted v1")

        # A retained read lock allows BEGIN IMMEDIATE and UPDATE but blocks COMMIT.
        blocker.execute("BEGIN")
        assert blocker.execute("SELECT rev FROM shipment").fetchone() == (1,)
        delays.clear()

        def release_reader(delay):
            delays.append(delay)
            assert outcome(db) == initial
            blocker.rollback()

        assert deliver_snapshot(db, *SCAN, pause=release_reader) == "updated"
        assert delays == [0.01]
        assert deliver_snapshot(db, *SCAN) == "replay"
        assert outcome(db)[0] == (501, "000021", 2, "scanned")
        print("commit busy: rolled back to v1, retry updated v2, replay")

        blocker.execute("BEGIN IMMEDIATE")
        delays.clear()

        def advance(delay):
            delays.append(delay)
            blocker.rollback()
            assert apply(db, "000021", 3, "delivered") == "updated"

        assert deliver_snapshot(db, *SCAN, pause=advance) == "stale"
        assert delays == [0.01]
        seen = outcome(db)
        assert seen == ((501, "000021", 3, "delivered"), [(101, 2), (102, 5)], 7, [])
        print("late retry: stale, retained", seen)

        blocker.execute("DROP TABLE shipment")
        delays.clear()
        try:
            deliver_snapshot(db, *SCAN, pause=delays.append)
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_ERROR and not delays
        else:
            raise AssertionError("schema error must escape immediately")
        print("schema error: no retry")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    with TemporaryDirectory(prefix="scan-busy-") as tmp:
        verify(Path(tmp) / "shipment.db")
