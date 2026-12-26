"""A listing cursor can pin yesterday's matches even outside explicit BEGIN."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from product_titles import import_titles, CHECK
from search_export import capture_from_file, capture_titles, ExportTooLarge
from verify_export import connect, HERE, OLD, NEW


def verify(path):
    with connect(path) as writer, connect(path) as listing:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("CREATE TABLE products(id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
        writer.executescript((HERE / "index.sql").read_text())
        import_titles(writer, OLD)
        with closing(listing.execute("SELECT id,title FROM products ORDER BY id")) as cursor:
            assert cursor.fetchone() == OLD[0]
            import_titles(writer, [(100, "short cable"), (102, "blue lamp"), (104, "red cable")])
            writer.execute(CHECK)
            assert not listing.in_transaction
            assert capture_titles(listing, "cable", 4) == OLD
            print("in_transaction=False; shared reader still sees 101/102/103")
            try:
                capture_from_file(path, "cable", 3)
            except ExportTooLarge:
                pass
            else:
                raise AssertionError("stale or truncated result")
            frozen = capture_from_file(path, "cable", 4)
            assert frozen == NEW == capture_from_file(path, "cable", 4)
            assert capture_from_file(path, "lamp", 1, substring=True) == ((102, "blue lamp"),)
            assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 1
            assert tuple(cursor) == OLD[1:]
        assert capture_titles(listing, "cable", 4) == NEW
        assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)
        print("cap=3 rejected; fresh=100/101/103/104; lamp=102; listing finished; WAL cleared")
        writer.execute("BEGIN")
        try:
            writer.execute("DELETE FROM products WHERE id=101")
            assert capture_from_file(path, "cable", 4) == NEW
        finally:
            writer.rollback()
        assert capture_from_file(path, "cable", 4) == frozen
        print("uncommitted delete invisible; retry after rollback unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory(prefix="fresh-export-") as tmp:
        verify(Path(tmp) / "catalog #1?.db")
    print("SQLite", sqlite3.sqlite_version, "temporary database removed")
