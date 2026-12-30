"""Apply trusted status snapshots only to registered shipments."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import sqlite3
import time

from verify import SCHEMA, connect, outcome

REVIEW = """
CREATE TABLE review (
    tracking TEXT NOT NULL,
    rev INTEGER NOT NULL,
    stored TEXT NOT NULL,
    received TEXT NOT NULL,
    PRIMARY KEY (tracking, rev, stored, received)
);
"""


def apply(db, tracking, rev, status, *, timeout=5.0):
    """Input has already passed source, identity, version and status validation."""
    with closing(connect(db, timeout=timeout)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        return apply_locked(con, tracking, rev, status)


def apply_locked(con, tracking, rev, status):
    """Caller holds BEGIN IMMEDIATE through the complete decision."""
    row = con.execute("SELECT rev, status FROM shipment WHERE tracking = ?",
                      (tracking,)).fetchone()
    if row is None:
        return "unknown"
    if rev < row[0]:
        return "stale"
    if rev == row[0]:
        if status == row[1]:
            return "replay"
        con.execute("""
            INSERT INTO review VALUES (?, ?, ?, ?)
            ON CONFLICT(tracking, rev, stored, received) DO NOTHING
        """, (tracking, rev, row[1], status))
        return "review"
    con.execute("UPDATE shipment SET rev = ?, status = ? WHERE tracking = ?",
                (rev, status, tracking))
    return "updated"


def deliver_snapshot(db, tracking, rev, status, *, pause=time.sleep):
    """Three attempts. The caller retains the delivery if the last one fails."""
    for delay in (0.01, 0.02, None):
        try:
            return apply(db, tracking, rev, status, timeout=0.05)
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY or delay is None:
                raise
        # apply has rolled back and closed its connection before we wait.
        pause(delay)


def main():
    with TemporaryDirectory(prefix="callback-") as root:
        db = Path(root) / "shipment.db"
        with closing(connect(db)) as con:
            con.executescript(SCHEMA + REVIEW)

        gate = Barrier(2, timeout=5)

        def deliver(_):
            gate.wait()
            return apply(db, "000021", 2, "scanned")

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(deliver, range(2)))
        assert results == ["replay", "updated"]
        for _ in range(2):
            result = apply(db, "000021", 2, "returned")
            assert result == "review"
        stale = apply(db, "000021", 1, "accepted")
        unknown = apply(db, "000022", 3, "scanned")
        assert (stale, unknown) == ("stale", "unknown")
        with closing(connect(db)) as reader:
            assert reader.execute("SELECT count(*) FROM shipment").fetchone() == (1,)
            reviews = reader.execute("SELECT * FROM review").fetchall()
            assert reviews == [("000021", 2, "scanned", "returned")]
        seen = outcome(db)
        assert seen == ((501, "000021", 2, "scanned"), [(101, 2), (102, 5)], 7, [])
        print("concurrent:", results, "late:", stale, "missing:", unknown)
        print("review:", reviews)
        print("after callbacks:", seen)


if __name__ == "__main__":
    main()
