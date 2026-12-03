"""Bucket shipment destinations and filter a local dispatch candidate set."""

from collections import defaultdict
from dataclasses import dataclass

import h3


RESOLUTION = 8


@dataclass(frozen=True)
class Shipment:
    shipment_id: str
    location: tuple[float, float]


def group_by_cell(shipments):
    cells = defaultdict(list)
    for shipment in shipments:
        cell = h3.latlng_to_cell(*shipment.location, RESOLUTION)
        cells[cell].append(shipment)
    return dict(cells)


def neighbor_candidates(cells, depot):
    origin = h3.latlng_to_cell(*depot, RESOLUTION)
    return sorted(
        (shipment for cell in h3.grid_disk(origin, 1)
         for shipment in cells.get(cell, ())),
        key=lambda shipment: shipment.shipment_id,
    )


def filter_by_radius(candidates, depot, radius_km):
    near = []
    for shipment in candidates:
        distance = h3.great_circle_distance(depot, shipment.location, unit="km")
        if distance <= radius_km:
            near.append((shipment.shipment_id, distance))
    return sorted(near, key=lambda match: (match[1], match[0]))
