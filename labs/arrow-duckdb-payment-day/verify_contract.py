"""Run after check.py on sealed, disjoint local payment exports."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from check import LOCAL, UTC, fixed, write


def reject(db, old, new, reason):
    try:
        fixed(db, old, new)
    except ValueError as error:
        assert str(error) == reason, error
    else:
        raise AssertionError(f"accepted {reason}")


def verify(root):
    old, new = root / "old.parquet", root / "new.parquet"
    wall = datetime(2026, 12, 22)
    instant = datetime(2026, 12, 21, 16, tzinfo=timezone.utc)
    write(old, LOCAL, [("A", wall, 700)])
    with duckdb.connect(":memory:") as db:
        write(new, UTC, [("B", instant, None)])
        reject(db, old, new, "missing cents")
        for amount in (pa.array(["1000"]), pa.array([10.0])):
            pq.write_table(pa.table({"ref": ["B"], "paid_at": pa.array([instant], type=UTC),
                                     "cents": amount}), new)
            reject(db, old, new, "cents contract mismatch")
        write(new, UTC, [("B", instant, 1000)])
        write(old, LOCAL, [("A", None, 700)])
        reject(db, old, new, "missing paid_at")

        # A null beyond the first 65,536 rows must also block publication.
        n = 65537
        pq.write_table(pa.table({
            "ref": [f"L{i}" for i in range(n)],
            "paid_at": pa.array([wall] * n, type=LOCAL),
            "cents": pa.array([1] * (n - 1) + [None], type=pa.int64()),
        }), old)
        reject(db, old, new, "missing cents")

        repaired = root / "reissued.parquet"
        write(repaired, LOCAL, [("A", wall, 700)])
        for zone in ("UTC", "America/Los_Angeles"):
            db.execute(f"SET TimeZone='{zone}'")
            assert fixed(db, repaired, new) == [("2026-12-22", 2, 1700)]
        write(old, LOCAL, [("A", wall, 0)])
        assert fixed(db, old, new) == [("2026-12-22", 2, 1000)]
        print("missing cents/time and wrong types blocked; row 65537 blocked")
        print("reissued: 2 payments / 1700 cents in both zones; explicit zero preserved")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable verification assertions")
    with TemporaryDirectory() as directory:
        verify(Path(directory))
