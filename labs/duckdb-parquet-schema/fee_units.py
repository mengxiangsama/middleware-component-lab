"""Normalize fees for a fixed, approved list of immutable Parquet files."""
from pathlib import Path

EXPECTED = {"cents-v1": "BIGINT", "yuan-v2": "DECIMAL(12,2)"}
TO_CENTS = {"cents-v1": "fee_amount", "yuan-v2": "CAST(fee_amount * 100 AS BIGINT)"}


def approved_detail(conn, manifest):
    if not manifest:
        raise ValueError("empty approved manifest")
    seen_files = set()
    result = {}
    for path, version in manifest:
        path = str(Path(path).resolve(strict=True))
        if path in seen_files or version not in EXPECTED:
            raise ValueError("duplicate file or unknown contract")
        seen_files.add(path)
        # List approved objects explicitly: no untrusted glob expansion.
        if any(char in path for char in "*?["):
            raise ValueError("path must be literal")
        shape = dict((row[0], row[1]) for row in conn.execute(
            "DESCRIBE SELECT * FROM read_parquet(?, hive_partitioning=false)", [path]
        ).fetchall())
        if shape.get("tracking_no") != "VARCHAR" or shape.get("fee_amount") != EXPECTED[version]:
            raise ValueError("schema does not match approved contract")
        cents_sql = TO_CENTS[version]  # Fixed by code, not supplied as SQL by the manifest.
        for tracking, cents in conn.execute(
            f"SELECT tracking_no, {cents_sql} FROM read_parquet(?, hive_partitioning=false)", [path]
        ).fetchall():
            if not tracking or (cents is not None and cents < 0):
                raise ValueError("invalid fee row")
            if tracking in result:
                raise ValueError("same tracking row appears twice; resolve source ownership")
            result[tracking] = cents
    if not result:
        raise ValueError("no fee rows under this report contract")
    return sorted(result.items())
