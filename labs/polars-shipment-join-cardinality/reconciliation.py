import polars as pl


WAREHOUSE_KEY = ("merchant_id", "warehouse_id")


def attach_warehouse_profiles(
    charges: pl.LazyFrame,
    warehouse_profiles: pl.LazyFrame,
) -> pl.LazyFrame:
    """Keep every charge and require unique warehouse profiles per merchant."""
    profiles = warehouse_profiles.select(
        *WAREHOUSE_KEY,
        "warehouse_name",
        pl.lit(True).alias("profile_found"),
    )
    return (
        charges.join(profiles, on=WAREHOUSE_KEY, how="left", validate="m:1")
        .with_columns(pl.col("profile_found").fill_null(False))
    )
