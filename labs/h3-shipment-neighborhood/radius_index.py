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


class DispatchSnapshot:
    """One depot, one serialized publisher. Keep old views readable during refresh."""

    def __init__(self, version, shipments):
        if type(version) is not int or version < 0:
            raise ValueError("invalid snapshot version")
        self._version = version
        self._base = RadiusIndex(shipments)
        self._changes = {}
        self._last = None

    @property
    def version(self):
        return self._version

    def advance(self, version, *, upserts=(), removed=()):
        """Each batch gives one final disposition per changed shipment."""
        if type(version) is not int or version not in (self.version, self.version + 1):
            raise ValueError("stale or missing dispatch batch")
        if isinstance(removed, (str, bytes)):
            raise ValueError("expected a collection of IDs")
        batch = {s.shipment_id: s for s in unique_snapshot(upserts)}
        for key in removed:
            if not isinstance(key, str) or not key.strip() or batch.get(key) is not None:
                raise ValueError("invalid or conflicting removal")
            batch[key] = None
        if version == self.version:
            if batch != self._last:
                raise ValueError("unverified or conflicting replay")
            return self
        result = DispatchSnapshot(version, ())
        result._base = self._base
        result._changes = self._changes | batch
        result._last = batch
        return result

    def _overlay(self, candidates):
        # Suppress the previous point even when its replacement is outside the radius.
        rows = [s for s in candidates if s.shipment_id not in self._changes]
        rows.extend(s for s in self._changes.values() if s is not None)
        return rows

    def query(self, depot, radius_km):
        rows = self._overlay(self._base.candidates(depot, radius_km))
        return filter_by_radius(rows, depot, radius_km)

    def compact(self):
        result = DispatchSnapshot(self.version, self._overlay(self._base._rows))
        result._last = self._last
        return result
