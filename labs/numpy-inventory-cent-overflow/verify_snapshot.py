"""Connect the warehouse scan ledger to NumPy valuation in a disposable database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

import numpy as np

from valuation import value_batch
from value import MAX_BIGINT

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python-counter-inventory-balance"))
from ledger import accept, initialize, seal


def reject(error, *args):
    try:
        value_batch(*args)
    except error:
        return
    raise AssertionError("invalid valuation accepted")


def run(path):
    initialize(path)
    prices = [("D", "west", "001", 500), ("D", "east", "001", 1200)]
    reject(ValueError, path, "D", prices)
    manifest = [("a", "east", "001", 1), ("b", "west", "001", 1)]
    for event in manifest:
        assert accept(path, "D", *event) == "accepted"
    report = seal(path, "D", [("east", "001", 2)], manifest)
    assert sum(n for _, _, n in report) == 0
    assert sum(n * p[-1] for (_, _, n), p in zip(report, prices)) == 700
    for invalid in (prices[:1], prices * 2, prices[:1] + [("D", "east", "1", 1200)],
                    prices[:1] + [("E", "east", "001", 1200)]):
        reject(ValueError, path, "D", invalid)
    assert value_batch(path, "D", prices) == (500, 1200)
    assert value_batch(path, "D", reversed(prices)) == (500, 1200)
    reject(ValueError, path, "D", prices[:1] + [("D", "east", "001", 1300)])
    print("units net=0 positional=+700; gain=500 loss=1200 net=-700; changed cost blocked")

    seal(path, "Z", [], [])
    assert value_batch(path, "Z", []) == (0, 0)
    seal(path, "L", [("east", "001", 2)], [])
    reject(OverflowError, path, "L", [("L", "east", "001", MAX_BIGINT)])
    seal(path, "R", [("east", "001", 30000)], [])
    gate = Barrier(2, timeout=5)

    def race(cost):
        gate.wait()
        try:
            return value_batch(path, "R", [("R", "east", "001", cost)])
        except ValueError as exc:
            assert str(exc) == "changed valuation"
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(race, [120000, 130000]))
    assert results.count(None) == 1
    winner = next(value for value in results if value is not None)
    assert winner in ((0, 3600000000), (0, 3900000000))
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT batch,gain,loss FROM stocktake_value ORDER BY batch").fetchall() == [
            ("D", 500, 1200), ("R", *winner), ("Z", 0, 0)]
    print("overflow left no row; concurrent costs one winner; reopened D, R, Z")
    print("NumPy", np.__version__, "SQLite", sqlite3.sqlite_version)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        run(Path(tmp) / "stocktake.db")
