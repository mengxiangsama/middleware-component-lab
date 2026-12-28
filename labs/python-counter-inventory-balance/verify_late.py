"""Persist post-close observations even when acknowledgments are lost."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase

from ledger import accept, connect, initialize, late_scans, seal


def verify(path):
    initialize(path)
    check = TestCase()
    book = [("east", "001", 2)]
    original = ("A:1", "east", "001", 1)
    changed = ("A:1", "east", "001", 2)
    extra = ("B:1", "west", "001", 1)
    batch = "day"
    accept(path, batch, *original)
    report = [["east", "001", -1]]
    check.assertEqual(seal(path, batch, book, [original]), report)
    check.assertEqual(accept(path, batch, *original), "replay")
    check.assertEqual(late_scans(path, batch), [])

    with closing(connect(path)) as db:
        db.execute("""CREATE TRIGGER reject_archive BEFORE INSERT ON late_scans
                      BEGIN SELECT RAISE(ABORT, 'archive unavailable'); END""")
        with check.assertRaisesRegex(sqlite3.IntegrityError, "archive unavailable"):
            accept(path, batch, *changed)
        check.assertEqual(late_scans(path, batch), [])
        db.execute("DROP TRIGGER reject_archive")
    accept(path, batch, *changed)  # Drop the response.
    check.assertEqual(accept(path, batch, *changed), "closed")
    check.assertEqual(late_scans(path, batch), [(*changed, "changed")])
    print("archive failure raised; retry and replay kept one changed observation")

    gate = Barrier(8)

    def deliver(_):
        gate.wait(timeout=5)
        return accept(path, batch, *extra)

    with ThreadPoolExecutor(max_workers=8) as pool:
        check.assertEqual(list(pool.map(deliver, range(8))), ["closed"] * 8)
    check.assertEqual(late_scans(path, batch), [(*changed, "changed"), (*extra, "new")])
    another = (*extra[:3], 3)
    check.assertEqual(accept(path, batch, *another), "closed")
    initialize(path)
    check.assertEqual(late_scans(path, batch),
                      [(*changed, "changed"), (*extra, "new"), (*another, "new")])
    check.assertEqual(late_scans(path, "night"), [])
    check.assertEqual(seal(path, batch, book, [original]), report)
    with closing(connect(path)) as db:
        check.assertEqual(db.execute("SELECT count(*) FROM scans").fetchone(), (1,))
    print("8 concurrent retries=1 new row; variants=3 scans=1 sealed=east:-1")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        verify(Path(directory) / "stocktake.db")
