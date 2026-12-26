"""Verify the payment date assigned by Arrow-backed Parquet and DuckDB."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

LOCAL = pa.timestamp("us")
UTC = pa.timestamp("us", tz="UTC")


def write(path, kind, values):
    schema = pa.schema([("ref", pa.string()), ("paid_at", kind), ("cents", pa.int64())])
    pq.write_table(pa.Table.from_pylist(
        [dict(ref=ref, paid_at=paid_at, cents=cents) for ref, paid_at, cents in values],
        schema=schema), path)


def approved(path, contract):
    types = {"shanghai_wall": LOCAL, "utc_instant": UTC}
    if contract not in types:
        raise ValueError("unknown timestamp contract")
    required = {"paid_at": types[contract], "cents": pa.int64()}
    with pq.ParquetFile(path) as source:
        schema = source.schema_arrow
        for name, expected in required.items():
            if schema.names.count(name) != 1 or schema.field(name).type != expected:
                raise ValueError(f"{name} contract mismatch")
        # Validate both columns before DuckDB can silently skip missing amounts.
        for batch in source.iter_batches(columns=list(required)):
            for name in required:
                if batch.column(name).null_count:
                    raise ValueError(f"missing {name}")
    return str(path)


def aggregate(db, inner, parameters):
    return db.execute(f"""
        SELECT CAST(timezone('Asia/Shanghai', instant) AS DATE)::VARCHAR,
               count(*), sum(cents)
        FROM ({inner})
        GROUP BY 1 ORDER BY 1
        """, parameters).fetchall()


def fixed(db, local, utc):
    return aggregate(db, """
        SELECT timezone('Asia/Shanghai', paid_at) AS instant, cents
        FROM read_parquet(?)
        UNION ALL
        SELECT paid_at AS instant, cents FROM read_parquet(?)
    """, [approved(local, "shanghai_wall"), approved(utc, "utc_instant")])


def verify(root):
    local, utc = root / "old.parquet", root / "new.parquet"
    write(local, LOCAL, [
        ("L1", datetime(2026, 12, 21, 23, 59, 59), 200),
        ("L2", datetime(2026, 12, 22, 23, 45), 1200),
    ])
    write(utc, UTC, [
        ("U1", datetime(2026, 12, 21, 15, 59, 59, tzinfo=timezone.utc), 300),
        ("U2", datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc), 500),
    ])
    with duckdb.connect(":memory:") as db:
        db.execute("SET TimeZone='UTC'")
        paths = [str(local), str(utc)]
        desc = db.execute("DESCRIBE SELECT paid_at FROM read_parquet(?, union_by_name=true)", [paths]).fetchone()
        assert desc[1] == "TIMESTAMP WITH TIME ZONE", desc
        mixed = aggregate(db, "SELECT paid_at AS instant, cents FROM read_parquet(?, union_by_name=true)", [paths])
        assert mixed == [("2026-12-21", 1, 300), ("2026-12-22", 2, 700),
                         ("2026-12-23", 1, 1200)], mixed
        correct = [("2026-12-21", 2, 500), ("2026-12-22", 2, 1700)]
        assert fixed(db, local, utc) == correct
        assert sum(r[2] for r in mixed) == sum(r[2] for r in correct) == 2200
        db.execute("SET TimeZone='America/Los_Angeles'")
        assert fixed(db, local, utc) == correct
        for path, contract in ((utc, "shanghai_wall"), (local, "unknown")):
            try:
                approved(path, contract)
            except ValueError:
                pass
            else:
                raise AssertionError("bad source timestamp contract accepted")
    print("PyArrow", pa.__version__, "DuckDB", duckdb.__version__)
    print("UTC session auto-union:", mixed, "; explicit:", correct, "; totals both 2200")
    print("explicit dates unchanged in Los Angeles session; bad contracts rejected")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable verification assertions")
    with TemporaryDirectory(prefix="payment-parquet-day-") as directory:
        verify(Path(directory))
