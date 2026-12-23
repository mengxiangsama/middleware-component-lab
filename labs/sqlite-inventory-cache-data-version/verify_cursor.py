import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import SKU, read_units, refresh, set_units
from watcher import StockWatcher


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def verify(path):
    with closing(sqlite3.connect(path, isolation_level=None)) as writer:
        check(writer.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        writer.execute("CREATE TABLE stock(sku TEXT PRIMARY KEY, units INTEGER NOT NULL)")
        writer.executemany("INSERT INTO stock VALUES (?, ?)", [(SKU, 4), ("100", 2), ("200", 3)])
        with closing(sqlite3.connect(path, isolation_level=None)) as shared, closing(
            StockWatcher(path)
        ) as watcher:
            cache = refresh(shared)
            check((cache.units, watcher.poll()), (4, 4))
            # Leave two rows unread while a different connection commits.
            with closing(shared.execute("SELECT sku, units FROM stock ORDER BY sku")) as export:
                check(export.fetchone(), (SKU, 4))
                set_units(writer, 8)
                check(read_units(writer), 8)
                check(shared.in_transaction, False)
                check((read_units(shared), refresh(shared, cache).units), (4, 4))
                check(watcher.poll(), 8)
                print("export open: in_transaction=False, committed=8, shared=4, dedicated=8")
            check(refresh(shared, cache).units, 8)
            writer.execute("BEGIN")
            set_units(writer, 99)
            check(watcher.poll(), 8)
            writer.rollback()
            check(watcher.poll(), 8)
            print("export closed: shared=8, uncommitted and rolled back: dedicated=8")
            writer.execute("DELETE FROM stock WHERE sku=?", (SKU,))
            check(watcher.poll(), None)
            check(watcher.poll(), None)
            writer.execute("INSERT INTO stock VALUES (?, 0)", (SKU,))
            check(watcher.poll(), 0)
        set_units(writer, 9)
        with closing(StockWatcher(path)) as reopened:
            check(reopened.poll(), 9)
        print("deleted=missing, restored=0, reopened=9 PASS")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="stock-export-") as folder:
        verify(Path(folder) / "store #1.db")
