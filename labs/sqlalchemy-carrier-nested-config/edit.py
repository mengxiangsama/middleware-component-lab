"""Versioned edits to one existing route. One short transaction per save."""
from copy import deepcopy

from sqlalchemy import JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.orm.exc import StaleDataError


class Base(DeclarativeBase):
    pass


class Route(Base):
    __tablename__ = "carrier_routing"
    id: Mapped[str] = mapped_column(primary_key=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    revision: Mapped[int] = mapped_column(nullable=False)
    __mapper_args__ = {"version_id_col": revision}


def stage_edit(session, route_id, expected_revision, *, days=None, fallback=None):
    """Caller validates access, supplies a fresh Session and commits before replying."""
    if not isinstance(route_id, str) or not route_id.strip():
        raise ValueError("missing route")
    if type(expected_revision) is not int or expected_revision < 1:
        raise ValueError("invalid revision")
    if (days is None) == (fallback is None):
        raise ValueError("edit exactly one setting")
    if days is not None and (type(days) is not int or days <= 0):
        raise ValueError("positive integer days required")
    if fallback is not None and type(fallback) is not bool:
        raise ValueError("boolean fallback required")

    route = session.get(Route, route_id)
    if route is None or route.revision != expected_revision:
        raise StaleDataError("reload the route and confirm the change")
    draft = deepcopy(route.config)
    if days is not None:
        draft["priority"]["days"] = days
    else:
        draft["westFallback"] = fallback
    route.config = draft
    return route
