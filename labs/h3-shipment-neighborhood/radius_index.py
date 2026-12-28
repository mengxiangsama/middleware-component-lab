"""Build once per frozen dispatch snapshot. Always refine with H3."""
from math import cos, radians, sin

from scipy.spatial import cKDTree

from shipment_cells import filter_by_radius, unique_snapshot, validate_query


def unit_vector(point):
    lat, lon = map(radians, point)
    return cos(lat) * cos(lon), cos(lat) * sin(lon), sin(lat)


class RadiusIndex:
    def __init__(self, shipments):
        self._rows = unique_snapshot(shipments)
        self._tree = cKDTree([unit_vector(row.location) for row in self._rows]) if self._rows else None

    def candidates(self, depot, radius_km):
        validate_query(depot, radius_km)
        if self._tree is None or radius_km >= 12600:
            return self._rows
        # Unit chord <= central angle. Use a lower radius than H3's 6371 km
        # to overfetch, plus a small absolute margin for rounding near zero.
        bound = radius_km / 6300 + 1e-12
        indices = self._tree.query_ball_point(unit_vector(depot), bound, eps=0)
        return tuple(self._rows[i] for i in indices)

    def query(self, depot, radius_km):
        return filter_by_radius(self.candidates(depot, radius_km), depot, radius_km)
