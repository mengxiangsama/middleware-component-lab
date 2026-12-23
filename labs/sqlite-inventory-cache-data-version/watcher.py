import sqlite3
from pathlib import Path

from verify import refresh


class StockWatcher:
    """One SKU on one polling thread. Keep exports on a separate connection."""

    def __init__(self, path):
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        self._db = sqlite3.connect(uri, uri=True, isolation_level=None)
        self._cache = None

    def poll(self):
        self._cache = refresh(self._db, self._cache)
        return self._cache.units

    def close(self):
        self._db.close()
        self._cache = None
