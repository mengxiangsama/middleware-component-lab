"""Real SQLite file, independent edit requests and overlapping ORM writers."""
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from edit import Base, Route, stage_edit


def verify(engine):
    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        for name in ("unsafe", "east"):
            db.add(Route(id=name, config={"priority": {"days": 3}, "westFallback": False}))

    def read(name="east"):
        with Session(engine) as db:
            route = db.get(Route, name)
            return route.revision, route.config

    def save(name, version, **change):
        with Session(engine) as db, db.begin():
            stage_edit(db, name, version, **change)

    # Even with ORM versioning, a new request loads today's row for yesterday's form.
    v1, form = read("unsafe")
    save("unsafe", v1, fallback=True)
    assert read("unsafe")[1]["westFallback"] is True
    form["priority"]["days"] = 5
    with Session(engine) as db, db.begin():
        db.get(Route, "unsafe").config = form
    assert read("unsafe") == (3, {"priority": {"days": 5}, "westFallback": False})
    print("whole stale form saved through fresh session: fallback lost at v3")

    save("east", 1, fallback=True)
    for stale in ({"days": 5}, {"fallback": True}):
        try:
            save("east", 1, **stale)
        except StaleDataError:
            pass
        else:
            raise AssertionError("accepted stale browser edit")
    assert read() == (2, {"priority": {"days": 3}, "westFallback": True})
    save("east", 2, days=5)
    assert read() == (3, {"priority": {"days": 5}, "westFallback": True})
    print("stale v1 rejected; confirmed v2 edit: v3 days=5 fallback=true")

    # The browser revision was current at load time, but another writer wins before flush.
    with Session(engine) as late:
        stage_edit(late, "east", 3, days=8)
        save("east", 3, fallback=False)
        try:
            late.commit()
        except StaleDataError:
            late.rollback()
        else:
            raise AssertionError("overwrote concurrent update")
    assert read() == (4, {"priority": {"days": 5}, "westFallback": False})
    save("east", 4, days=8)
    for bad in (True, "5", None):
        try:
            save("east", bad, days=9)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid version")
    assert read() == (5, {"priority": {"days": 8}, "westFallback": False})
    print("flush conflict rolled back; confirmed v4 edit: v5 days=8 fallback=false")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory() as root:
        engine = create_engine(f"sqlite:///{Path(root) / 'route.db'}")
        try:
            verify(engine)
        finally:
            engine.dispose()
