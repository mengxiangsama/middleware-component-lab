#!/usr/bin/env python3
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import sqlalchemy
from sqlalchemy import JSON, create_engine
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

class Base(DeclarativeBase):
    pass

class Route(Base):
    __tablename__ = "carrier_routing"
    id: Mapped[str] = mapped_column(primary_key=True)
    config: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON), nullable=False)

with TemporaryDirectory(prefix="sqlalchemy-carrier-config-") as directory:
    database = Path(directory) / "routing.db"
    engine = create_engine(f"sqlite:///{database}")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session, session.begin():
            session.add(Route(id="east", config={"westFallback": False, "priority": {"days": 3}}))

        def from_new_session():
            with Session(engine) as reader:
                return reader.get(Route, "east").config

        with Session(engine) as writer:
            route = writer.get(Route, "east")
            route.config["priority"]["days"] = 5
            assert route.config["priority"]["days"] == 5 and not writer.is_modified(route)
            writer.commit()
        lost = from_new_session()
        assert lost == {"westFallback": False, "priority": {"days": 3}}, lost

        with Session(engine) as writer:
            route = writer.get(Route, "east")
            route.config["westFallback"] = True
            assert writer.is_modified(route)
            writer.commit()
        shallow = from_new_session()
        assert shallow == {"westFallback": True, "priority": {"days": 3}}, shallow

        with Session(engine) as writer:
            route = writer.get(Route, "east")
            draft = deepcopy(dict(route.config))
            draft["priority"]["days"] = 5
            route.config = draft
            assert writer.is_modified(route)
            writer.commit()
        committed = from_new_session()
        assert committed == {"westFallback": True, "priority": {"days": 5}}, committed

        with Session(engine) as writer:
            route = writer.get(Route, "east")
            draft = deepcopy(dict(route.config))
            draft["priority"]["days"] = 8
            route.config = draft
            writer.flush()
            writer.rollback()
        assert from_new_session() == committed
    finally:
        engine.dispose()

print(f"SQLAlchemy {sqlalchemy.__version__}; nested_local=5 persisted=3; "
      f"top_level_persisted={shallow}; copied_nested_persisted={committed}; "
      f"rollback_retained_days=5; temp_db_removed={not database.exists()}")
