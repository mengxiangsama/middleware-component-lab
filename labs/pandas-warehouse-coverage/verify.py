from coverage_report import summarize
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

report, unassigned = summarize(raw, expected)
assert unassigned.iloc[0].tolist() == [1, 1, 1190]
assert report["status"].tolist() == ["complete", "unknown", "absent"]
assert report.loc["east", ["rows", "values", "known_cents"]].tolist() == [2, 2, 0]
assert report.loc["west", ["rows", "values"]].tolist() == [1, 0]
assert pd.isna(report.loc["west", "known_cents"])
assert pd.isna(report.loc["south", "known_cents"])
assert report["fee_cents"].isna().all()
assert report["rows"].sum() + unassigned["rows"].sum() == len(raw) == 4
assert report["known_cents"].sum() + unassigned["known_cents"].sum() == 1190
print(f"pandas {pd.__version__}: unsafe summary {legacy.to_dict()}")
print("missing warehouse bucket=1190; publication blocked")

batch = pd.DataFrame({
    "warehouse": ["east", "west", "west", "south"],
    "fee_cents": pd.array([0, 0, None, None], dtype="Int64"),
})
roster = expected + ["north"]
before, errors = summarize(batch, roster)
assert errors.empty
assert before["status"].tolist() == ["complete", "partial", "unknown", "absent"]
assert before.loc["east", "fee_cents"] == 0
assert before.loc["west", "known_cents"] == 0
assert before.loc[["west", "south", "north"], "fee_cents"].isna().all()
print("east=0 west=partial(known=0) south=unknown north=absent")

batch.loc[2, "fee_cents"] = 125
after, _ = summarize(batch, roster)
assert after.loc["west", "fee_cents"] == 125
assert pd.isna(before.loc["west", "fee_cents"])
pd.testing.assert_frame_equal(after, summarize(batch.iloc[::-1], roster)[0])
assert summarize(batch.iloc[:0], roster)[0]["status"].eq("absent").all()
for bad in [expected[:2], expected + ["east"], []]:
    try:
        summarize(batch, bad)
    except ValueError:
        continue
    raise AssertionError("bad roster accepted")
print("west corrected=125; reordered replay unchanged; empty batch absent")

for pair in [(2**63 - 1, 1), (-(2**63), -1)]:
    overflow = pd.DataFrame({"warehouse": ["west", "west"],
                             "fee_cents": pd.array(pair, dtype="Int64")})
    try:
        summarize(overflow, roster)
    except OverflowError:
        continue
    raise AssertionError("wrapped total accepted")
print("Int64 overflow and underflow rejected")
