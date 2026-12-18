"""Check that a historical order is never matched to a future price."""
import pandas as pd


def seconds(*values):
    return pd.Timestamp("2026-12-07T10:00:00Z") + pd.to_timedelta(list(values), unit="s")


prices = pd.DataFrame({
    "warehouse": ["E", "E", "W", "E"], "sku": ["000042"] * 4,
    "effective_at": seconds(5, 0, 33, 0),
    "cents": pd.array([1490, 1090, 990, 1190], dtype="Int64"),
    "revision": pd.array([3, 1, 8, 2], dtype="Int64"),
})
orders = pd.DataFrame({
    "order": ["E-stale", "W-exact", "E-before", "E-at-limit", "E-no-history"],
    "warehouse": ["E", "W", "E", "E", "E"], "sku": ["000042"] * 5,
    "ordered_at": seconds(36, 33, 4, 35, -1),
})
keys = {"left_on": "ordered_at", "right_on": "effective_at", "by": ["warehouse", "sku"]}
left = orders.sort_values("ordered_at")
right = prices.sort_values(["effective_at", "revision"])
right = right.drop_duplicates(["warehouse", "sku", "effective_at"], keep="last")


def match(**options):
    return pd.merge_asof(left, right, **keys, **options).set_index("order")


bad = match(direction="nearest")
assert bad.at["E-before", "cents"] == 1490
assert bad.at["E-before", "effective_at"] > bad.at["E-before", "ordered_at"]
assert match(direction="backward").at["E-stale", "cents"] == 1490
try:
    pd.merge_asof(orders.sort_values(["warehouse", "ordered_at"]), right, **keys)
except ValueError as exc:
    assert "left keys must be sorted" in str(exc)
else:
    raise AssertionError("incorrect warehouse-first sort passed")

checked = match(direction="backward", tolerance=pd.Timedelta("30s"))
assert len(checked) == len(orders)
assert str(checked.revision.dtype) == "Int64"  # no float conversion on missing quotes
assert checked.at["E-before", "cents"] == 1190  # choose explicit revision 2 at t=0
assert checked.at["E-before", "revision"] == 2
assert checked.at["W-exact", "cents"] == 990
assert checked.at["E-at-limit", "cents"] == 1490
assert pd.isna(checked.at["E-stale", "cents"])
assert pd.isna(checked.at["E-no-history", "cents"])
assert (checked.effective_at.dropna() <= checked.loc[checked.effective_at.notna(), "ordered_at"]).all()
print(f"pandas={pd.__version__} nearest_future=1490 backward=1190 revision=2")
print("west_exact=990 age_30s=1490 age_31s=UNKNOWN no_prior=UNKNOWN warehouse_first_sort=REJECTED")
