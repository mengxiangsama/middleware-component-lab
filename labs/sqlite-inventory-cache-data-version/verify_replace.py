"""Publish closed, uniquely named stock snapshots via a local symlink."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import SKU
from watcher import StockWatcher


def build(path, units):
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute("CREATE TABLE stock(sku TEXT PRIMARY KEY, units INTEGER NOT NULL)")
            db.execute("INSERT INTO stock VALUES (?, ?)", (SKU, units))


def publish(link, name):
    staged = link.with_suffix(".next")
    staged.symlink_to(name)
    os.replace(staged, link)


def expect_error(watcher, error):
    try:
        watcher.poll()
    except error:
        return
    raise AssertionError(f"expected {error.__name__}")


def main(root):
    link = root / "current"
    build(root / "a.db", 4)
    build(root / "b.db", 0)
    build(root / "c.db", 9)
    with closing(sqlite3.connect(root / "bad.db")) as db:
        db.execute("CREATE TABLE unrelated(id INTEGER)")

    publish(link, "a.db")
    with closing(StockWatcher(link)) as watcher:
        assert watcher.poll() == 4
        publish(link, "b.db")
        units = watcher.poll()
        print(f"a=4 switched_to_b={units}")
        assert units == 0 and watcher.poll() == 0
        publish(link, "absent.db")
        expect_error(watcher, FileNotFoundError)
        assert not (root / "absent.db").exists()
        publish(link, "bad.db")
        expect_error(watcher, sqlite3.OperationalError)
        print("missing=unavailable bad_schema=unavailable")
        build(root / "text.db", "unknown")
        build(root / "fraction.db", 1.5)
        for name, rows in (("null.db", [(SKU, None)]),
                           ("duplicate.db", [(SKU, 4), (SKU, 0)])):
            with closing(sqlite3.connect(root / name)) as db, db:
                db.execute("CREATE TABLE stock(sku TEXT, units INTEGER)")
                db.executemany("INSERT INTO stock VALUES (?, ?)", rows)

        for name in ("text.db", "fraction.db", "null.db", "duplicate.db"):
            publish(link, name)
            expect_error(watcher, ValueError)
            expect_error(watcher, ValueError)
        publish(link, "b.db")
        assert watcher.poll() == 0
        print("text fraction null duplicate rejected twice; recovered=0")
        publish(link, "c.db")
        assert watcher.poll() == 9
        publish(link, "a.db")
        assert watcher.poll() == 4
        print(f"restored=9 rollback=4 SQLite {sqlite3.sqlite_version} PASS")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        main(Path(tmp))
