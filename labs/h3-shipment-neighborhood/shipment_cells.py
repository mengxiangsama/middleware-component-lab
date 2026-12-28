"""Bucket shipment destinations and filter a local dispatch candidate set."""

from math import isfinite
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


def _number(value, bound):
    return type(value) in (int, float) and -bound <= value <= bound


def _point(point):
    if (not isinstance(point, tuple) or len(point) != 2
            or not _number(point[0], 90) or not _number(point[1], 180)):
        raise ValueError("expected a (latitude, longitude) tuple")


def complete_radius(shipments, depot, radius_km):
    """Scan one depot's entire pending snapshot, never a prefiltered ring."""
    validate_query(depot, radius_km)
    return filter_by_radius(unique_snapshot(shipments), depot, radius_km)


def validate_query(depot, radius_km):
    _point(depot)
    if (type(radius_km) not in (int, float) or radius_km < 0
            or (type(radius_km) is float and not isfinite(radius_km))):
        raise ValueError("expected a finite nonnegative radius in km")


def unique_snapshot(shipments):
    unique = {}
    for item in shipments:
        if not isinstance(item.shipment_id, str) or not item.shipment_id.strip():
            raise ValueError("missing shipment ID")
        _point(item.location)
        if unique.setdefault(item.shipment_id, item).location != item.location:
            raise ValueError("conflicting locations in one snapshot")
    return tuple(unique.values())
