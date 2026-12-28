"""Atomic receipts for changed settings. Authorize the actor before calling."""
import json

from sqlalchemy.orm import Mapped, Session, mapped_column

from edit import Base, Route, stage_edit


class Receipt(Base):
    __tablename__ = "route_receipt"
    route_id: Mapped[str] = mapped_column(primary_key=True)
    request_id: Mapped[str] = mapped_column(primary_key=True)
    actor: Mapped[str]
    command: Mapped[str]
    revision: Mapped[int]
    previous: Mapped[str]


def save(engine, route_id, request_id, actor, version, *, days=None, fallback=None):
    for key in (route_id, request_id, actor):
        if not isinstance(key, str) or not key.strip():
            raise ValueError("missing identity")
    command = json.dumps([version, days, fallback], allow_nan=False)
    with Session(engine) as db, db.begin():
        receipt = db.get(Receipt, (route_id, request_id))
        if receipt is not None:
            if (receipt.actor, receipt.command) != (actor, command):
                raise ValueError("request id reused")
            return receipt.revision

        current = db.get(Route, route_id)
        before = current.config if current else None
        route = stage_edit(db, route_id, version, days=days, fallback=fallback)
        if before == route.config:
            raise ValueError("unchanged setting")
        previous = before["priority"]["days"] if days is not None else before["westFallback"]
        db.flush()  # Check the version and obtain the new revision before writing its receipt.
        db.add(Receipt(route_id=route_id, request_id=request_id, actor=actor,
                       command=command, revision=route.revision, previous=json.dumps(previous)))
        return route.revision
