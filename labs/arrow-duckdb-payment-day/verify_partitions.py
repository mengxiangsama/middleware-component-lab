"""Exercise file columns with conflicting Hive-style ancestor directory names."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pyarrow.parquet as pq

from check import LOCAL, UTC, fixed, reconciled, write


def reject(old, new, ledger):
    try:
        reconciled(old, new, ledger)
    except ValueError as error:
        assert str(error) == "missing=1 extra=1", error
    else:
        raise AssertionError("accepted an inconsistent payment ledger")


def verify(root):
    wall = datetime(2026, 12, 22)
    instant = datetime(2026, 12, 21, 16, tzinfo=timezone.utc)
    a, b = ("01", instant, 100), ("1", instant, 200)
    expected = [("2026-12-22", 2, 300)]
    for directory in ("cents=900", "ref=OTHER", "paid_at=2026-12-25"):
        folder = root / directory
        folder.mkdir()
        old, new, ledger = (folder / name for name in ("old.parquet", "new.parquet", "ledger.parquet"))
        write(old, LOCAL, [("01", wall, 100)])
        write(new, UTC, [b])
        write(ledger, UTC, [a, ("1", instant, 250)])
        with duckdb.connect(":memory:") as db:
            if directory == "cents=900":
                with pq.ParquetFile(new) as source:
                    assert source.read()["cents"].to_pylist() == [200]
                for paths in ([str(old), str(new)], [str(ledger)]):
                    assert db.execute("SELECT sum(cents) FROM read_parquet(?)", [paths]).fetchone() == (1800,)
                print("auto: files=1800 ledger=1800; physical totals 300 vs 350")
            assert fixed(db, old, new) == expected
        reject(old, new, ledger)
        write(ledger, UTC, [a, b])
        assert reconciled(old, new, ledger) == expected
        assert reconciled(old, new, ledger) == expected
        print(directory, "mismatch blocked; reissued 2026-12-22 2/300 twice")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory() as temp:
        verify(Path(temp))
