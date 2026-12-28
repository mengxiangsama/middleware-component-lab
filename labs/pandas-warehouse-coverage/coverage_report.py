"""Summarize one already deduplicated, closed warehouse statement."""
import pandas as pd


def summarize(raw, expected):
    roster = pd.Index(expected, name="warehouse")
    if roster.empty or not roster.is_unique or not all(
        isinstance(key, str) and key.strip() for key in roster
    ):
        raise ValueError("invalid warehouse roster")
    if not raw["warehouse"].dropna().isin(roster).all():
        raise ValueError("warehouse outside roster")
    if raw["fee_cents"].dtype != pd.Int64Dtype():
        raise TypeError("expected nullable Int64 cents")

    rows = raw.assign(warehouse=pd.Categorical(raw["warehouse"], categories=roster))
    groups = rows.groupby("warehouse", dropna=False, observed=True)["fee_cents"]
    # Check the exact sum in Python integers before the fixed-width reduction.
    for _, amounts in groups:
        total = sum(int(value) for value in amounts.dropna())
        if not -(2**63) <= total < 2**63:
            raise OverflowError("warehouse total exceeds Int64 cents")
    observed = pd.DataFrame({
        "rows": groups.size(),
        "values": groups.count(),
        "known_cents": groups.sum(min_count=1),
    })
    report = observed.reindex(roster)
    for column in ("rows", "values"):
        report[column] = report[column].fillna(0).astype("int64")

    report["status"] = "partial"
    report.loc[report["values"] == 0, "status"] = "unknown"
    report.loc[report["rows"] == 0, "status"] = "absent"
    complete = (report["rows"] > 0) & (report["rows"] == report["values"])
    report.loc[complete, "status"] = "complete"
    unassigned = observed[observed.index.isna()]
    # Unassigned tickets could belong to any warehouse in this batch.
    report["fee_cents"] = report["known_cents"].where(complete & unassigned.empty)
    return report, unassigned


def reconcile_tickets(raw, manifest, expected, batch):
    """One closed snapshot, one charge per ticket, independent manifest of ticket ownership."""
    def valid(key):
        return isinstance(key, str) and bool(key) and key.strip() == key

    if not valid(batch) or manifest.empty:
        raise ValueError("need an identified batch and a nonempty manifest")
    keys = ["batch", "ticket", "warehouse"]
    facts = keys + ["fee_cents"]
    for frame, columns in ((manifest, keys), (raw, facts)):
        if not frame.columns.is_unique or set(frame.columns) != set(columns):
            raise ValueError("unexpected snapshot columns")
        for field in keys:
            if not all(valid(key) for key in frame[field]):
                raise ValueError("invalid identity")
        if not frame["batch"].eq(batch).all():
            raise ValueError("wrong batch")
    if raw["fee_cents"].dtype != pd.Int64Dtype():
        raise TypeError("expected nullable Int64 cents")
    if manifest["ticket"].duplicated().any():
        raise ValueError("duplicate manifest ticket")

    unique = raw.drop_duplicates(subset=facts)
    if unique["ticket"].duplicated().any():
        raise ValueError("conflicting ticket facts")
    # Join on ownership too. A ticket moved to another warehouse cannot balance the batch.
    matched = manifest.merge(unique, on=keys, how="outer", indicator=True, validate="one_to_one")
    missing = int(matched["_merge"].eq("left_only").sum())
    extra = int(matched["_merge"].eq("right_only").sum())
    if missing or extra:
        raise ValueError(f"missing={missing} extra={extra}")
    return summarize(matched, expected)
