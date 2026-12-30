"""Compare full ordered results, including unrounded H3 distances."""
from math import nextafter
from random import Random

import h3
import numpy
import scipy

from radius_index import DispatchSnapshot, RadiusIndex
from shipment_cells import Shipment, complete_radius


def check_updates(rows, queries):
    from unittest import TestCase

    case = TestCase()
    center = (0, 179.999)
    original = DispatchSnapshot(40, rows)
    current = {s.shipment_id: s for s in rows}
    updates = [Shipment("A", (0, 170)), Shipment("outside", center),
               Shipment("new", (0, -179.999))]
    changed = original.advance(41, upserts=updates, removed=["B"])
    current.update((s.shipment_id, s) for s in updates)
    del current["B"]
    assert changed.advance(41, upserts=reversed(updates), removed=["B"]) is changed
    assert [k for k, _ in original.query(center, .65)] == ["A", "B", "across"]
    assert [k for k, _ in changed.query(center, .65)] == ["outside", "across", "new"]
    for version, patch in [(40, {}), (43, {}), (41, {"removed": ["B"]}),
                           (42, {"upserts": updates, "removed": ["new"]}),
                           (42, {"upserts": [Shipment("new", (91, 0))]}),
                           (42, {"removed": "outside"})]:
        with case.assertRaises(ValueError):
            changed.advance(version, **patch)
    for point, radius in queries:
        assert changed.query(point, radius) == complete_radius(current.values(), point, radius)

    returned = [Shipment("B", center), Shipment("A", center)]
    latest = changed.advance(42, upserts=returned, removed=["new"])
    compacted = latest.compact()
    assert compacted.advance(42, upserts=returned, removed=["new"]) is compacted
    current.update((s.shipment_id, s) for s in returned)
    del current["new"]
    for point, radius in queries:
        expected = complete_radius(current.values(), point, radius)
        assert latest.query(point, radius) == compacted.query(point, radius) == expected
    assert [k for k, _ in compacted.query(center, .65)] == ["A", "B", "outside", "across"]
    assert [k for k, _ in changed.query(center, .65)] == ["outside", "across", "new"]
    print("v40=A,B,across v41=outside,across,new v42=A,B,outside,across")
    print("updates: 2 batches x 7 full comparisons, 6 rejected, replay and compaction OK")


def verify():
    rng = Random(829)
    rows = [Shipment(str(i), (rng.uniform(-90, 90), rng.uniform(-180, 180)))
            for i in range(50000)]
    rows += [
        Shipment("edge", (31.2359119, 121.4688244)),
        Shipment("across", (0, -179.999)),
        Shipment("pole", (89.999, 180)),
        Shipment("B", (0, 179.999)),
        Shipment("A", (0, 179.999)),
        Shipment("outside", (0, 179.99312)),
    ]
    rows.append(rows[-1])
    index = RadiusIndex(reversed(rows))
    depot = (0, 179.999)
    edge = (31.2302, 121.47)
    boundary = h3.great_circle_distance(edge, (31.2359119, 121.4688244), unit="km")
    queries = [(depot, 0.65), ((89.999, 0), 0.65), (edge, 0.65),
               (edge, boundary), (edge, nextafter(boundary, 0)), (depot, 0),
               (depot, 12600)]
    for point, radius in queries:
        assert index.query(point, radius) == complete_radius(rows, point, radius)
    check_updates(rows, queries)
    found = index.query(depot, 0.65)
    assert [item[0] for item in found] == ["A", "B", "across"]
    assert "pole" in dict(index.query((89.999, 0), 0.65))
    assert "edge" in dict(index.query(edge, boundary))
    assert "edge" not in dict(index.query(edge, nextafter(boundary, 0)))
    candidates = index.candidates(depot, 0.65)
    assert "outside" in {s.shipment_id for s in candidates}
    assert RadiusIndex([]).query(depot, 0) == []
    try:
        RadiusIndex([*rows, Shipment("A", (1, 1))])
    except ValueError:
        assert index.query(depot, 0.65) == found
    else:
        raise AssertionError("conflicting coordinates accepted")
    print("scipy", scipy.__version__, "numpy", numpy.__version__, "h3", h3.versions())
    print(f"unique={len(rows)-1} full_matches={len(queries)} candidates={len(candidates)} kept=A,B,across")
    print("pole=hit boundary=in below=out conflict=old_snapshot_preserved")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    verify()
