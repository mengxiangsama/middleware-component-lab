"""Start a disposable PostgreSQL server and write from a separate process."""
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import os
from pathlib import Path
import runpy
import signal
import sys

import psycopg
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from audit import Base, Route, save
from notify_routes import install, poll, subscribe
from route_cache import Policy, RouteCache


def connect(config):
    return create_engine("postgresql+psycopg://", creator=lambda: psycopg.connect(**config))


def writer(config, request, version, days):
    engine = connect(config)
    try:
        return os.getpid(), save(engine, "east", request, "ops", version, days=days)
    finally:
        engine.dispose()


def verify(config, data):
    with psycopg.connect(**config) as db:
        assert Path(db.execute("SHOW data_directory").fetchone()[0]).resolve() == data.resolve()
        assert db.info.server_version == 170008
    engine = connect(config)
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session, session.begin():
            session.add(Route(id="east", config={"priority": {"days": 3}, "westFallback": False}))
        with psycopg.connect(**config) as db:
            install(db)
        cache = RouteCache(engine, "east", 600)
        assert cache.get() == Policy(1, 3, False)

        with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as pool:
            def edit(key, revision, days):
                pid, result = pool.submit(writer, config, key, revision, days).result(timeout=15)
                assert pid != os.getpid() and result == revision + 1

            with subscribe(config, cache) as listener:
                with psycopg.connect(**config) as db:
                    db.execute("UPDATE carrier_routing SET revision=99 WHERE id='east'")
                    db.rollback()
                assert poll(listener, cache, 0.2) == (False, Policy(1, 3, False))
                edit("A", 1, 5)
                assert poll(listener, cache, 3) == (True, Policy(2, 5, False))
                edit("A", 1, 5)
                assert poll(listener, cache, 0.2) == (False, Policy(2, 5, False))
                print("rollback quiet; committed v2/5 days notified; replay quiet")

            edit("B", 2, 7)
            assert cache.get() == Policy(2, 5, False)
            with subscribe(config, cache) as listener:
                assert cache.get() == Policy(3, 7, False)
                assert poll(listener, cache, 0.2) == (False, Policy(3, 7, False))
                edit("C", 3, 9)
                assert poll(listener, cache, 3) == (True, Policy(4, 9, False))
                print("offline v2; resubscribe v3/7 days without replay; live v4/9 days")
    finally:
        engine.dispose()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    harness = Path(__file__).resolve().parents[1] / "postgres-order-timeout-close" / "verify.py"
    isolated = runpy.run_path(str(harness))
    signal.signal(signal.SIGTERM, isolated["stop"])
    isolated["main"](Path(sys.argv[1]).resolve(), exercise=verify)
