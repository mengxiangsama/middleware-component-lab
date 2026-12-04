"""Convert a warehouse's business date into SQL bounds on UTC epoch seconds."""

from datetime import date, datetime, time, timedelta
from sqlite3 import Connection
from zoneinfo import ZoneInfo


def utc_epoch_bounds(day: date, warehouse_zone: str) -> tuple[int, int]:
    zone = ZoneInfo(warehouse_zone)
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    return int(start.timestamp()), int(end.timestamp())


def read_shipments(
    db: Connection, warehouse: str, start: int, end: int
) -> list[tuple[str, int]]:
    return db.execute(
        """
        SELECT id, freight_cents
        FROM shipment
        WHERE warehouse = ? AND shipped_at >= ? AND shipped_at < ?
        ORDER BY shipped_at, id
        """,
        (warehouse, start, end),
    ).fetchall()
