from datetime import date, datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl

REPORT_ZONE = ZoneInfo("Asia/Shanghai")


def weekly_warehouse_freight(
    csv_source: str | Path, start_day: date, end_day: date
) -> pl.LazyFrame:
    """Build a report for the Beijing date interval [start_day, end_day)."""
    if end_day <= start_day:
        raise ValueError("end_day must come after start_day")

    start_utc = datetime.combine(start_day, time.min, REPORT_ZONE).astimezone(timezone.utc)
    end_utc = datetime.combine(end_day, time.min, REPORT_ZONE).astimezone(timezone.utc)

    return (
        pl.scan_csv(
            csv_source,
            schema_overrides={
                "warehouse": pl.String,
                "shipped_at_utc": pl.String,
                "freight_fen": pl.Int64,
            },
        )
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
