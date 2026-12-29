"""Atomic receipts for changed settings. Authorize the actor before calling."""
import json

from sqlalchemy.orm import Mapped, Session, mapped_column

from sqlalchemy.orm.exc import StaleDataError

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
    try:
        return _save_once(engine, route_id, request_id, actor, version, days, fallback, command)
    except StaleDataError:
        # The failed transaction has rolled back. A duplicate may have won the UPDATE.
        with Session(engine) as db:
            receipt = db.get(Receipt, (route_id, request_id))
            if receipt is None:
                raise
            return _replay(receipt, actor, command)


def _replay(receipt, actor, command):
    if (receipt.actor, receipt.command) != (actor, command):
        raise ValueError("request id reused")
    return receipt.revision


def _save_once(engine, route_id, request_id, actor, version, days, fallback, command):
    with Session(engine) as db, db.begin():
        receipt = db.get(Receipt, (route_id, request_id))
        if receipt is not None:
            return _replay(receipt, actor, command)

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
