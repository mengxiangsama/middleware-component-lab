"""Rebuild warehouse labels on an already enriched reconciliation extract."""
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl

from reconciliation import attach_warehouse_profiles


def check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def refresh(charges, profiles):
    return attach_warehouse_profiles(charges, profiles).collect().sort("shipment_id")


def verify(path):
    charges = pl.LazyFrame({
        "shipment_id": ["001", "002", "003"],
        "merchant_id": ["A", "B", "A"],
        "warehouse_id": ["east", "east", "west"],
        "fee_cents": [120, 510, 700],
        "batch": ["v1"] * 3,
    })
    old = pl.LazyFrame({
        "merchant_id": ["A", "B"],
        "warehouse_id": ["east", "east"],
        "warehouse_name": ["A-old", "B-old"],
    })
    current = pl.LazyFrame({
        "merchant_id": ["B", "A"],
        "warehouse_id": ["east", "west"],
        "warehouse_name": ["B-new", "A-west"],
    })
    original = refresh(charges, old)
    original.write_parquet(path)
    source = pl.scan_parquet(path)
    refreshed = refresh(source, current)
    fields = ["shipment_id", "warehouse_name", "profile_found", "fee_cents"]
    check(refreshed.select(fields).rows(), [
        ("001", None, False, 120),
        ("002", "B-new", True, 510),
        ("003", "A-west", True, 700),
    ])
    check(refreshed.columns, original.columns)
    check(refreshed["fee_cents"].sum(), 1330)
    check(refreshed.equals(refresh(charges, current)), True)
    check(refreshed.equals(refresh(refreshed.lazy(), current)), True)
    print("001 missing, 002 B-new, 003 A-west; 3 rows, 1330 cents; replay equals fresh")
    try:
        refresh(source, pl.concat([current, current]))
    except pl.exceptions.ComputeError as exc:
        if "m:1" not in str(exc):
            raise
    else:
        raise AssertionError("duplicate profile accepted")
    check(pl.read_parquet(path).equals(original), True)
    check(refresh(source, current).equals(refreshed), True)
    print("duplicate rejected; original Parquet unchanged; corrected retry OK")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="profile-refresh-") as folder:
        verify(Path(folder) / "previous.parquet")
