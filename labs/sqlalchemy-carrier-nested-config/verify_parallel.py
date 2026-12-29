"""Force two real ORM writers to arrive at the versioned UPDATE together."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from audit import Base, Receipt, Route, save


def verify(engine):
    Base.metadata.create_all(engine)
    check = TestCase()
    gate = Barrier(2, timeout=5)
    updates = []

    @event.listens_for(engine, "before_cursor_execute")
    def synchronize(conn, cursor, statement, params, context, many):
        if statement.startswith("UPDATE carrier_routing "):
            gate.wait()

    @event.listens_for(engine, "after_cursor_execute")
    def count_updates(conn, cursor, statement, params, context, many):
        if statement.startswith("UPDATE carrier_routing "):
            updates.append(cursor.rowcount)

    def submit(args):
        key, actor, days = args
        try:
            return save(engine, route_id, key, actor, 1, days=days)
        except StaleDataError:
            return "stale"
        except ValueError as exc:
            check.assertEqual(str(exc), "request id reused")
            return "reused"

    first = ("A", "alice", 5)
    cases = [(first, 2), (("A", "alice", 8), "reused"),
             (("A", "bob", 5), "reused"), (("B", "alice", 5), "stale")]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, (other, expected) in enumerate(cases * 5):
            route_id = f"east-{i}"
            with Session(engine) as db, db.begin():
                db.add(Route(id=route_id, config={"priority": {"days": 3}, "westFallback": False}))
            updates.clear()
            results = list(pool.map(submit, [first, other]))
            check.assertCountEqual(updates, [0, 1])
            check.assertCountEqual(results, [2, expected])
            key, actor, days = (first, other)[results.index(2)]
            with Session(engine) as db:
                route = db.get(Route, route_id)
                receipt = db.scalars(select(Receipt).where(Receipt.route_id == route_id)).one()
                check.assertEqual((route.revision, route.config["priority"]["days"]), (2, days))
                check.assertEqual((receipt.request_id, receipt.actor, receipt.revision), (key, actor, 2))
            check.assertEqual(submit((key, actor, days)), 2)
            check.assertEqual(len(updates), 2)
    print("20 races: UPDATE rowcounts 1/0, one receipt per route, winner replay stable")
    print("same command=5 double v2; changed command or actor=10 rejected; other key=5 stale")


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        engine = create_engine("sqlite:///" + str(Path(root) / "routes.db"))
        try:
            verify(engine)
        finally:
            engine.dispose()
