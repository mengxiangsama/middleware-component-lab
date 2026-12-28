"""Run against a fresh file. Fail the receipt insert after the route UPDATE."""
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from audit import Base, Receipt, Route, save


def verify(engine):
    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        db.add(Route(id="east", config={"priority": {"days": 3}, "westFallback": False}))

    def state():
        with Session(engine) as db:
            route = db.get(Route, "east")
            history = [(x.actor, x.previous, x.command, x.revision)
                       for x in db.scalars(select(Receipt).order_by(Receipt.revision))]
            return route.revision, route.config["priority"]["days"], history

    def submit(key="A", actor="alice", version=1, days=5):
        return save(engine, "east", key, actor, version, days=days)

    with engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TRIGGER block_receipt BEFORE INSERT ON route_receipt
            WHEN (SELECT revision FROM carrier_routing WHERE id = NEW.route_id) = 2
            BEGIN SELECT RAISE(ABORT, 'receipt blocked'); END
        """)
    try:
        submit()
    except IntegrityError as error:
        assert "receipt blocked" in str(error)
    else:
        raise AssertionError("receipt failure expected")
    assert state() == (1, 3, [])
    print("receipt failure rolled back: v1 days=3 receipts=0")
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER block_receipt")

    submit()  # Ignore the response.
    submit("B", "bob", 2, 8)
    engine.dispose()
    assert submit() == 2
    expected = (3, 8, [("alice", "3", "[1, 5, null]", 2), ("bob", "5", "[2, 8, null]", 3)])
    assert state() == expected
    print("A replay=v2 current=v3 days=8 history=alice:3->5,bob:5->8")
    for args, error in [({"actor": "bob"}, ValueError), ({"days": 6}, ValueError),
                        ({"version": 3}, ValueError), ({"key": "C"}, StaleDataError),
                        ({"key": "D", "version": 3, "days": 8}, ValueError)]:
        try:
            submit(**args)
        except error:
            assert state() == expected
        else:
            raise AssertionError(args)
    print("conflicts, stale form and no-op rejected: receipts=2")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        engine = create_engine("sqlite:///" + str(Path(directory) / "routes.db"))
        try:
            verify(engine)
        finally:
            engine.dispose()
