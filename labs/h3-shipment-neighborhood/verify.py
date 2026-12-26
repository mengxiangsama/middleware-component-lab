import unittest

import h3

from shipment_cells import RESOLUTION, Shipment, complete_radius, filter_by_radius, group_by_cell, neighbor_candidates


DEPOT = (31.2304, 121.4737)
SHIPMENTS = [
    Shipment("shipment-101", (31.2315, 121.4742)),
    Shipment("shipment-102", (31.2324, 121.4725)),
    Shipment("shipment-103", (31.2344, 121.4779)),
    Shipment("shipment-104", (31.2382, 121.4792)),
    Shipment("shipment-105", (31.2510, 121.4910)),
]


class ShipmentNeighborhoodTest(unittest.TestCase):
    def setUp(self):
        self.cells = group_by_cell(SHIPMENTS)

    def test_one_ring_misses_an_in_range_destination(self):
        depot = (31.2302, 121.47)
        edge = Shipment("edge", (31.2359119, 121.4688244))
        cells = group_by_cell([edge])
        self.assertEqual(h3.grid_distance(h3.latlng_to_cell(*depot, RESOLUTION), next(iter(cells))), 2)
        self.assertEqual(neighbor_candidates(cells, depot), [])
        distance = h3.great_circle_distance(depot, edge.location, unit="km")
        self.assertAlmostEqual(distance, 0.64489543)
        rows = [edge, Shipment("B", depot), Shipment("A", depot), SHIPMENTS[-1], edge]
        matches = [("A", 0.0), ("B", 0.0), ("edge", distance)]
        self.assertEqual(complete_radius(rows, depot, 0.65), matches)
        self.assertEqual(complete_radius(reversed(rows), depot, distance), matches)
        self.assertEqual(complete_radius(rows, depot, 0), matches[:2])
        print(f"grid steps=2; one ring misses edge; full scan=A,B,edge ({distance:.6f} km)")

    def test_bad_snapshot_fails_before_dispatch(self):
        rows = [Shipment("A", DEPOT)]
        for bad in [Shipment("A", (0, 0)), Shipment("B", (121, 31)),
                    Shipment("B", (31, float("nan"))), Shipment("", DEPOT)]:
            with self.assertRaises(ValueError):
                complete_radius(rows + [bad], DEPOT, 0.65)
        for radius in [-1, True, float("nan"), float("inf")]:
            with self.assertRaises(ValueError):
                complete_radius(rows, DEPOT, radius)
        self.assertEqual(complete_radius(rows, DEPOT, 0.65), [("A", 0.0)])
        print("invalid batches=8 rejected; corrected retry=A")

    def test_cell_groups(self):
        self.assertEqual(h3.latlng_to_cell(*DEPOT, RESOLUTION), "88309959d1fffff")
        summary = {
            cell: [shipment.shipment_id for shipment in shipments]
            for cell, shipments in self.cells.items()
        }
        self.assertEqual(summary, {
            "88309959d1fffff": ["shipment-101", "shipment-102"],
            "88309959d3fffff": ["shipment-103"],
            "88309959dbfffff": ["shipment-104"],
            "88309958e3fffff": ["shipment-105"],
        })
        print("occupied H3 cells:", {cell: len(shipments) for cell, shipments in sorted(summary.items())})

    def test_grid_candidates_and_spherical_distance(self):
        candidates = neighbor_candidates(self.cells, DEPOT)
        candidate_ids = [shipment.shipment_id for shipment in candidates]
        self.assertEqual(candidate_ids, ["shipment-101", "shipment-102", "shipment-103", "shipment-104"])

        nearby = filter_by_radius(candidates, DEPOT, 0.65)
        self.assertEqual([shipment_id for shipment_id, _ in nearby],
                         ["shipment-101", "shipment-102", "shipment-103"])
        self.assertEqual([round(distance, 3) for _, distance in nearby], [0.131, 0.250, 0.598])
        outside = h3.great_circle_distance(DEPOT, candidates[-1].location, unit="km")
        self.assertGreater(outside, 0.65)
        print("one-ring candidates:", ", ".join(candidate_ids))
        print("within 0.65 km:", ", ".join(f"{shipment_id} ({distance:.3f} km)"
                                          for shipment_id, distance in nearby))
        print(f"shipment-104 dropped by radius ({outside:.3f} km); shipment-105 outside grid candidates")


if __name__ == "__main__":
    versions = h3.versions()
    print(f"H3 Python {versions['python']}, H3 Core {versions['c']}")
    unittest.main(verbosity=2)
