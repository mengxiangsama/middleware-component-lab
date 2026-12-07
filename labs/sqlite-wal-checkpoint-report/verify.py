import sqlite3
import tempfile
from pathlib import Path


def committed_rows(conn):
    return conn.execute("SELECT COUNT(*), SUM(units) FROM scan").fetchone()


def checkpoint(conn, mode):
    assert mode in {"PASSIVE", "TRUNCATE"}
    return conn.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()


with tempfile.TemporaryDirectory(prefix="shipment-wal-") as directory:
    path = Path(directory) / "shipment.db"
    wal = path.with_name(path.name + "-wal")
    reader, writer, maint = (sqlite3.connect(path, isolation_level=None) for _ in range(3))
    try:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        maint.execute("PRAGMA busy_timeout=0")
        writer.execute("CREATE TABLE scan(id TEXT PRIMARY KEY, units INTEGER NOT NULL)")
        writer.execute("INSERT INTO scan VALUES ('000021', 2)")
        # Populate the reader's snapshot from a known clean starting point.
        assert checkpoint(maint, "TRUNCATE") == (0, 0, 0)
        reader.execute("BEGIN")
        assert committed_rows(reader) == (1, 2)
        writer.execute("INSERT INTO scan VALUES ('000042', 5)")
        assert committed_rows(maint) == (2, 7)
        assert committed_rows(reader) == (1, 2)

        size_before = wal.stat().st_size
        passive = checkpoint(maint, "PASSIVE")
        assert passive[0] == 0 and passive[1] > passive[2] >= 0, passive
        incomplete = checkpoint(maint, "TRUNCATE")
        assert incomplete[0] == 1, incomplete
        assert wal.stat().st_size == size_before > 0
        print(f"SQLite={sqlite3.sqlite_version} old={committed_rows(reader)} "
              f"new={committed_rows(maint)} PASSIVE={passive} "
              f"TRUNCATE={incomplete} bytes={size_before}")

        reader.execute("COMMIT")
        assert checkpoint(maint, "TRUNCATE") == (0, 0, 0)
        assert wal.stat().st_size == 0
        assert committed_rows(reader) == committed_rows(writer) == (2, 7)
        print("reader closed: TRUNCATE=(0, 0, 0) bytes=0 scan_rows=2 units=7")
    finally:
        for conn in (maint, writer, reader):
            conn.close()
