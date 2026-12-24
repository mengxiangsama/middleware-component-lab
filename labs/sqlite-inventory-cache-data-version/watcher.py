import sqlite3
from pathlib import Path

from verify import refresh


class StockWatcher:
    """One SKU on one polling thread. Keep exports on a separate connection."""

    def __init__(self, path):
        self._path = Path(path).absolute()
        self._target = self._path.resolve(strict=True)
        self._db = self._open(self._target)
        self._cache = None

    @staticmethod
    def _open(target):
        return sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, isolation_level=None)

    def poll(self):
        if self._db is None:
            raise sqlite3.ProgrammingError("closed stock watcher")
        # Pin the target at poll start. Published file names must never be reused.
        target = self._path.resolve(strict=True)
        if target != self._target:
            candidate = self._open(target)
            try:
                fresh = refresh(candidate)
            except BaseException:
                candidate.close()
                raise
            self._db.close()
            self._db, self._target, self._cache = candidate, target, fresh
        else:
            self._cache = refresh(self._db, self._cache)
        return self._cache.units

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None
        self._cache = None
