"""Assert the diagnostic output for this fixture; not a general binlog decoder."""
import re
import sys
from pathlib import Path

folder = Path(sys.argv[1])

def updates(mode):
    rows = []
    section = None
    for line in (folder / f"{mode}.txt").read_text().splitlines():
        if line == "### UPDATE `lab_shipping`.`shipment`":
            rows.append(({}, {}))
            section = None
        elif line == "### WHERE":
            section = rows[-1][0]
        elif line == "### SET":
            section = rows[-1][1]
        elif match := re.fullmatch(r"###   @(\d+)=(NULL|-?\d+)(?: /\*.*\*/)?", line):
            ordinal, value = match.groups()
            section[int(ordinal)] = None if value == "NULL" else int(value)
    return rows

minimal = updates("MINIMAL")
full = updates("FULL")
assert minimal == [
    ({1: 1}, {2: 20, 4: 2}),
    ({1: 1}, {3: None, 4: 3}),
    ({1: 1}, {2: 30, 4: 4}),
], minimal
assert full == [
    ({1: 2, 2: 10, 3: 881234, 4: 1}, {1: 2, 2: 20, 3: 881234, 4: 2}),
    ({1: 2, 2: 20, 3: 881234, 4: 2}, {1: 2, 2: 20, 3: None, 4: 3}),
    ({1: 2, 2: 20, 3: None, 4: 3}, {1: 2, 2: 30, 3: None, 4: 4}),
], full
assert (folder / "latest.txt").read_text().splitlines() == [
    "1\t30\tNULL\t4", "2\t30\tNULL\t4",
]

def shipment_event(before, after):
    """This consumer emits a historical snapshot only on 10 -> 20."""
    if not {1, 2, 3, 4} <= before.keys() or not {1, 2, 3, 4} <= after.keys():
        raise ValueError("IMAGE_INCOMPLETE")
    if (before[2], after[2]) == (10, 20):
        if after[3] is None:
            raise ValueError("TRACKING_REQUIRED")
        return after[1], after[4], after[3]
    return None

try:
    shipment_event(*minimal[0])
except ValueError as exc:
    assert str(exc) == "IMAGE_INCOMPLETE"
else:
    raise AssertionError("incomplete row must not become a snapshot")
assert shipment_event(*full[0]) == (2, 2, 881234)
assert shipment_event(*full[1]) is None and shipment_event(*full[2]) is None
print("MINIMAL rev=2: missing old status and tracking; reject snapshot")
print("MINIMAL rev=3: tracking explicitly NULL (not omitted)")
print("FULL rev=2: event=(shipment=2, rev=2, tracking=881234)")
print("latest: rev=4, tracking=NULL, not equivalent to the original event")
print("rollback: no rev=5 in either log")
