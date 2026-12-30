"""One process, one existing route, monotonically increasing committed revisions."""
from dataclasses import dataclass
from math import isfinite
from threading import Lock
from time import monotonic

from sqlalchemy.orm import Session

from audit import Route, save


@dataclass(frozen=True)
class Policy:
    revision: int
    days: int
    west_fallback: bool


class RouteCache:
    def __init__(self, engine, route_id, ttl, *, clock=monotonic):
        if not isfinite(ttl) or ttl <= 0:
            raise ValueError("positive finite TTL required")
        self.engine, self.route_id = engine, route_id
        self._ttl, self._clock = ttl, clock
        self._lock = Lock()
        self._minimum = 0
        self._value = None
        self._expires = 0

    def edit(self, request_id, actor, version, **change):
        revision = save(self.engine, self.route_id, request_id, actor, version, **change)
        self.committed(revision)
        return revision

    def committed(self, revision):
        """Only accept verified commits for this route. An old replay cannot lower the floor."""
        if type(revision) is not int or revision <= 0:
            raise ValueError("invalid revision")
        with self._lock:
            self._minimum = max(self._minimum, revision)

    def _read(self):
        with Session(self.engine) as session:
            row = session.get(Route, self.route_id)
            if row is None:
                raise LookupError(self.route_id)
            return Policy(row.revision, row.config["priority"]["days"], row.config["westFallback"])

    def get(self):
        for _ in range(2):
            with self._lock:
                start = self._clock()
                if (self._value is not None and self._value.revision >= self._minimum
                        and start < self._expires):
                    return self._value
            candidate = self._read()  # No cache lock during SQL.
            with self._lock:
                if candidate.revision < self._minimum or self._clock() >= start + self._ttl:
                    continue
                self._minimum = candidate.revision
                self._value = candidate
                self._expires = start + self._ttl
                return candidate
        raise RuntimeError("fresh route unavailable")
