"""Keep the version seen by the rider, even when a return leaves the same point."""
from dispatch import DEPOT, RADIUS_KM
from radius_index import DispatchSnapshot
from shipment_cells import Shipment


class DispatchPreview:
    def __init__(self, db, previous=None):
        if db.in_transaction:
            raise ValueError("refresh on an idle connection after commit")
        rows = db.execute("SELECT id, lat, lon, version FROM pending WHERE claimed_by IS NULL")
        self._entries = {key: (Shipment(key, (lat, lon)), version)
                         for key, lat, lon, version in rows}
        if any(type(v) is not int or not 1 <= v < 2**63 for _, v in self._entries.values()):
            raise ValueError("invalid shipment version")
        if previous is None:
            self._index = DispatchSnapshot(0, (point for point, _ in self._entries.values()))
        else:
            # Full read, incremental spatial update. A version-only change still
            # replaces the selection token in _entries, even with no tree delta.
            old = previous._entries
            moved = [point for key, (point, _) in self._entries.items()
                     if key not in old or point != old[key][0]]
            self._index = previous._index.advance(
                previous._index.version + 1, upserts=moved, removed=old.keys() - self._entries.keys())

    def offer(self):
        """Pass the selected pairs unchanged to dispatch.claim, including on retry."""
        return [(key, self._entries[key][1])
                for key, _ in self._index.query(DEPOT, RADIUS_KM)]
