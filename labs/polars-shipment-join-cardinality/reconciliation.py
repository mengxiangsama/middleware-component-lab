import polars as pl


WAREHOUSE_KEY = ("merchant_id", "warehouse_id")


def attach_warehouse_profiles(
    charges: pl.LazyFrame,
    warehouse_profiles: pl.LazyFrame,
) -> pl.LazyFrame:
    """Replace derived profile fields while keeping charge data and unmatched rows.

    warehouse_name and profile_found are owned by this step. Rename any
    independent historical values before calling it.
    """
    # Otherwise the left-side values win the original names on a second join.
    charges = charges.drop("warehouse_name", "profile_found", strict=False)
    profiles = warehouse_profiles.select(
        *WAREHOUSE_KEY,
        "warehouse_name",
        pl.lit(True).alias("profile_found"),
    )
    return (
        charges.join(profiles, on=WAREHOUSE_KEY, how="left", validate="m:1")
        .with_columns(pl.col("profile_found").fill_null(False))
    )
