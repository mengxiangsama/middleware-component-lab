import pandas as pd

expected = ["east", "west", "south"]
raw = pd.DataFrame({
    "warehouse": ["east", "east", "west", None],
    "fee_cents": pd.array([0, 0, None, 1190], dtype="Int64"),
})
assert set(raw["warehouse"].dropna()) <= set(expected)
rows = raw.assign(warehouse=pd.Categorical(raw["warehouse"], categories=expected))
legacy = rows.groupby("warehouse", dropna=True, observed=False)["fee_cents"].sum()
assert legacy.to_dict() == {"east": 0, "west": 0, "south": 0}

groups = rows.groupby("warehouse", dropna=False, observed=True)["fee_cents"]
observed = pd.DataFrame({
    "rows": groups.size(),
    "values": groups.count(),
    "fee_cents": groups.sum(min_count=1),
})
assert observed.loc[observed.index.isna(), ["rows", "values", "fee_cents"]].iloc[0].tolist() == [1, 1, 1190]
assert observed.loc["east"].tolist() == [2, 2, 0]
assert observed.loc["west", "rows"] == 1 and observed.loc["west", "values"] == 0
assert pd.isna(observed.loc["west", "fee_cents"])

report = pd.DataFrame(index=pd.Index(expected, name="warehouse")).join(observed)
assert pd.isna(report.loc["south", "rows"]) and pd.isna(report.loc["south", "fee_cents"])
assert int(observed["rows"].sum()) == len(rows) == 4
assert int(observed["fee_cents"].sum(min_count=1)) == int(raw["fee_cents"].sum()) == 1190
print(f"pandas {pd.__version__}: unsafe summary {legacy.to_dict()}")
print("east=0 explicitly; west has a row but fee missing; south has no rows")
print("missing warehouse bucket=1190; observed 4 source rows, 1190 known cents")
