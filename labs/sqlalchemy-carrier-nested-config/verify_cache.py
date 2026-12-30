"""Delay a real SQLite result after closing the SQLAlchemy session."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from audit import Base, Route, save
from route_cache import Policy, RouteCache


def verify(engine):
    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        db.add(Route(id="east", config={"priority": {"days": 3}, "westFallback": False}))

    ready, release = Event(), Event()
    now = [0]

    class Delayed(RouteCache):
        reads = 0

        def _read(self):
            self.reads += 1
            value = super()._read()
            if self.reads == 1:
                assert value == Policy(1, 3, False)
                ready.set()
                assert release.wait(5)
            return value

    cache = Delayed(engine, "east", 10, clock=lambda: now[0])
    with ThreadPoolExecutor(max_workers=1) as pool:
        old = pool.submit(cache.get)
        try:
            assert ready.wait(5)
            assert cache.edit("A", "alice", 1, days=5) == 2
            assert cache.get() == Policy(2, 5, False)
        finally:
            release.set()
        assert old.result(timeout=5) == Policy(2, 5, False)
    assert cache.reads == 2
    assert cache.edit("B", "bob", 2, fallback=True) == 3
    assert cache.get() == Policy(3, 5, True)
    assert cache.edit("A", "alice", 1, days=5) == 2
    try:
        cache.edit("C", "alice", 1, days=4)
    except StaleDataError:
        pass
    else:
        raise AssertionError("stale edit accepted")
    assert cache.get() == Policy(3, 5, True) and cache.reads == 3
    print("late v1 returned v2/5 days; replay and stale edit kept v3/5 days/fallback on")

    # Bypass notification to model a missed refresh. Hits must not extend expiry.
    assert save(engine, "east", "D", "bob", 3, days=7) == 4
    now[0] = 9
    assert cache.get() == Policy(3, 5, True) and cache.reads == 3
    now[0] = 10
    assert cache.get() == Policy(4, 7, True) and cache.reads == 4
    print("missed notice: t=9 v3; t=10 v4/7 days/fallback on")

    class Slow(RouteCache):
        def _read(self):
            value = super()._read()
            now[0] += 10
            return value

    try:
        Slow(engine, "east", 10, clock=lambda: now[0]).get()
    except RuntimeError as exc:
        assert str(exc) == "fresh route unavailable"
    else:
        raise AssertionError("expired result served")
    print("two expired reads: unavailable")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        engine = create_engine(f"sqlite:///{Path(folder) / 'routes.db'}")
        try:
            verify(engine)
        finally:
            engine.dispose()
