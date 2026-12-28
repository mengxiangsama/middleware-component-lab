"""Compare full ordered results, including unrounded H3 distances."""
from math import nextafter
from random import Random

import h3
import numpy
import scipy

from radius_index import RadiusIndex
from shipment_cells import Shipment, complete_radius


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
    verify()
