"""Distinguish an idle handheld from one still offline at stocktake close."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase

from ledger import ManifestMismatch, accept, connect, finish, initialize, register, seal


def verify(path):
    initialize(path)
    close_batch = partial(seal, require_devices=True)
    check = TestCase()
    reject = check.assertRaises
    book = [("east", "001", 3)]
    first = ("A:1", "east", "001", 1)
    second = ("A:2", "east", "001", 1)
    batch = "morning"
    with check.assertRaisesRegex(ManifestMismatch, "missing roster"):
        close_batch(path, batch, book, [])
    reject(ValueError, register, path, batch, [])
    register(path, batch, ["A", "B"])
    register(path, batch, ["B", "A"])
    reject(ManifestMismatch, register, path, batch, ["A"])
    accept(path, batch, *first)
    finish(path, batch, "A", 2)
    reject(ManifestMismatch, finish, path, batch, "C", 0)
    reject(ManifestMismatch, finish, path, batch, "A", 1)
    with check.assertRaisesRegex(ManifestMismatch, "missing device completion"):
        close_batch(path, batch, book, [first, second])
    finish(path, batch, "B", 0)
    finish(path, batch, "B", 0)
    with check.assertRaisesRegex(ManifestMismatch, "missing sequence"):
        close_batch(path, batch, book, [first])
    for invalid in ("B:1", "A:02", "C:2", "A:3"):
        reject(ManifestMismatch, close_batch, path, batch, book, [first, (invalid, *second[1:])])
    with check.assertRaisesRegex(ManifestMismatch, "receipts differ"):
        close_batch(path, batch, book, [first, second])
    with closing(connect(path)) as db:
        check.assertEqual(db.execute("SELECT count(*) FROM sealed").fetchone(), (0,))
    check.assertEqual(accept(path, batch, *second), "accepted")
    for rows in ([first, second], [second, first]):
        check.assertEqual(close_batch(path, batch, book, rows), [["east", "001", -1]])
    reject(ManifestMismatch, finish, path, batch, "B", 1)
    print("no_roster=blocked offline=blocked zero=confirmed gap=blocked missing_upload=blocked replay=east:-1")

    for i in range(12):
        key = f"empty-{i}"
        register(path, key, ["B"])
        gate = Barrier(2)

        def mark():
            gate.wait(timeout=5)
            finish(path, key, "B", 0)

        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(mark)
            gate.wait(timeout=5)
            try:
                result = close_batch(path, key, book, [])
            except ManifestMismatch as exc:
                check.assertEqual(exc.args[0], "missing device completion")
            else:
                check.assertEqual(result, [["east", "001", -3]])
            task.result()
        check.assertEqual(close_batch(path, key, book, []), [["east", "001", -3]])
    print("12 completion/seal races converged; explicit empty=east:-3", sqlite3.sqlite_version)


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        verify(Path(root) / "stocktake.db")
