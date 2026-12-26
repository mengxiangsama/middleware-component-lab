from datetime import date, datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl

REPORT_ZONE = ZoneInfo("Asia/Shanghai")


def weekly_warehouse_freight(
    csv_source: str | Path, start_day: date, end_day: date, *, overlapping: bool = False
) -> pl.LazyFrame:
    """Build a report for the Beijing date interval [start_day, end_day).

    overlapping=True loads and checks a single merchant snapshot eagerly.
    Otherwise the input must already be disjoint.
    """
    if end_day <= start_day:
        raise ValueError("end_day must come after start_day")

    start_utc = datetime.combine(start_day, time.min, REPORT_ZONE).astimezone(timezone.utc)
    end_utc = datetime.combine(end_day, time.min, REPORT_ZONE).astimezone(timezone.utc)

    source = pl.scan_csv(
        csv_source,
        schema_overrides={
            "shipment_id": pl.String,
            "warehouse": pl.String,
            "status": pl.String,
            "shipped_at_utc": pl.String,
            "freight_fen": pl.Int64,
        },
    )
    if overlapping:
        # Freeze the same rows we validate. Filtering first could hide a
        # cancellation or a correction that moved a shipment to another week.
        rows = source.select(
            "shipment_id", "warehouse", "status", "shipped_at_utc", "freight_fen"
        ).collect()
        for name in rows.columns:
            column = rows[name]
            if column.null_count() or (
                column.dtype == pl.String and (column.str.strip_chars() == "").any()
            ):
                raise ValueError(f"missing report field: {name}")
        ids = rows["shipment_id"]
        if (ids != ids.str.strip_chars()).any():
            raise ValueError("padded shipment_id")
        distinct = rows.unique()
        if distinct["shipment_id"].is_duplicated().any():
            raise ValueError("conflicting shipment versions")
        source = distinct.lazy()

    return (
        source
        .filter(pl.col("status") == "SHIPPED")
        .with_columns(
            pl.col("shipped_at_utc")
            .str.to_datetime(format="%Y-%m-%dT%H:%M:%SZ", time_zone="UTC", strict=True)
            .alias("shipped_at")
        )
        .filter(pl.col("shipped_at").is_between(start_utc, end_utc, closed="left"))
        .with_columns(
            pl.col("shipped_at")
            .dt.convert_time_zone(REPORT_ZONE.key)
            .dt.truncate("1w")
            .dt.date()
            .alias("week_start")
        )
        .group_by("week_start", "warehouse")
        .agg(
            pl.len().alias("shipments"),
            pl.col("freight_fen").sum().alias("total_freight_fen"),
        )
        .sort("week_start", "warehouse")
    )
