from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier

from ledger import DisputedScan, ManifestMismatch, accept, connect, initialize, seal
from verify_ledger import fails


first = ("A-1", "east", "001", 1)
last = ("B-1", "west", "001", 1)
book = [("east", "001", 2)]
manifest = [first, last]
report = [["east", "001", -1], ["west", "001", 1]]


def check(path):
    initialize(path)
    assert accept(path, "d", *first) == "accepted"
    fails(ManifestMismatch, seal, path, "d", book, manifest)
    fails(ManifestMismatch, seal, path, "d", book, [last])
    fails(ManifestMismatch, seal, path, "d", book, [first, first])
    fails(ManifestMismatch, seal, path, "d", book, [(*first[:3], 2)])
    assert accept(path, "d", *last) == "accepted"
    fails(ManifestMismatch, seal, path, "d", book, [first])
    assert seal(path, "d", book, manifest) == report
    initialize(path)
    assert seal(path, "d", book, reversed(manifest)) == report
    fails(ManifestMismatch, seal, path, "d", [], manifest)
    fails(ManifestMismatch, seal, path, "d", book, [last])
    assert accept(path, "d", *first) == "replay"
    assert accept(path, "d", "A-1", "east", "001", 2) == "closed"
    assert accept(path, "d", "A-2", "east", "001", 1) == "closed"
    with closing(connect(path)) as db:
        err = fails(sqlite3.IntegrityError, db.execute,
                    "INSERT INTO scans VALUES (?, ?, ?, ?, ?)", ("d", "C", "east", "001", 1))
        assert "stocktake sealed" in str(err)
        assert db.execute("SELECT count(*) FROM scans WHERE batch='d'").fetchone() == (2,)
    assert seal(path, "d", book, manifest) == report
    print("manifest checked; sealed east -1 west +1; reopen replay; late insert blocked")

    assert accept(path, "bad", *first) == "accepted"
    assert accept(path, "bad", "A-1", "east", "001", 2) == "conflict"
    fails(DisputedScan, seal, path, "bad", book, [first])
    for invalid in ("", b"", {}):
        fails(ValueError, seal, path, "empty", book, invalid)
    assert seal(path, "empty", book, []) == [["east", "001", -2]]
    print("disputed batch blocked; explicit empty manifest east -2")


def race(path, batch):
    assert accept(path, batch, *first) == "accepted"
    gate = Barrier(2, timeout=5)

    def close_batch():
        gate.wait()
        try:
            return seal(path, batch, book, [first])
        except ManifestMismatch:
            return "mismatch"

    def upload():
        gate.wait()
        return accept(path, batch, *last)

    with ThreadPoolExecutor(2) as workers:
        close_result = workers.submit(close_batch)
        upload_result = workers.submit(upload)
        result, status = close_result.result(), upload_result.result()
    if status == "closed":
        assert result == seal(path, batch, book, [first]) == [["east", "001", -1]]
    else:
        assert status == "accepted" and result == "mismatch"
        assert seal(path, batch, book, manifest) == report


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "ledger.db"
        check(path)
        for n in range(20):
            race(path, f"race-{n}")
        print("20 seal/upload races: no accepted row omitted")
