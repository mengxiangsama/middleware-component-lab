"""A repeated index needs accumulation, not buffered advanced assignment."""
import numpy as np

events = [
    ("scan-1", "E", "000042", 2), ("scan-2", "E", "000042", 5),
    ("scan-2", "E", "000042", 5),  # Same event redelivered.
    ("undo-1", "E", "000042", -1),
    ("scan-3", "E", "42", 3),
    ("scan-4", "W", "000042", 4), ("undo-4", "W", "000042", -4),
]


def unique_events(rows):
    seen = {}
    for event_id, warehouse, sku, delta in rows:
        fact = (warehouse, sku, delta)
        if event_id in seen and seen[event_id] != fact:
            raise ValueError("event identity conflict")
        seen[event_id] = fact
    return list(seen.values())


accepted = unique_events(events)
keys = sorted({(warehouse, sku) for warehouse, sku, _ in accepted})
position = {key: idx for idx, key in enumerate(keys)}
idx = np.array([position[(warehouse, sku)] for warehouse, sku, _ in accepted], dtype=np.intp)
delta = np.array([change for _, _, change in accepted], dtype=np.int64)
wrong = np.zeros(len(keys), dtype=np.int64)
wrong[idx] += delta
right = np.zeros_like(wrong)
np.add.at(right, idx, delta)
assert [*zip(keys, wrong.tolist())] == [(("E", "000042"), -1), (("E", "42"), 3), (("W", "000042"), -4)]
assert [*zip(keys, right.tolist())] == [(("E", "000042"), 6), (("E", "42"), 3), (("W", "000042"), 0)]
assert len(events) == 7 and len(accepted) == 6
assert right.sum() == delta.sum() == 9
try:
    unique_events(events + [("scan-2", "E", "000042", 6)])
except ValueError as exc:
    assert str(exc) == "event identity conflict"
else:
    raise AssertionError("conflicting event was silently added")
print(f"numpy={np.__version__} buffered={wrong.tolist()} accumulated={right.tolist()}")
print("received=7 unique=6 total_delta=9 same_identity_conflict=REJECTED")
