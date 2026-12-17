"""Explicit retirement for one SKU; the floor is separate from expiring cache values."""
from pathlib import Path

from verify import sql
from warehouse_reader import UnconfirmedStock

LUA = Path(__file__).with_name("roster_retention.lua").read_text()


def command(cache, sku, epoch, op, *args, key_epoch=None):
    # Hash tag keeps both keys colocated if adapted to Redis Cluster (not tested).
    prefix = f"stock:retained:{{{sku}}}"
    return cache.eval(LUA, 2, prefix + ":min",
                      prefix + f":v:{epoch if key_epoch is None else key_epoch}",
                      op, str(epoch), *args)


def total_at(db, cache, sku, epoch, *, before_fill=lambda: None):
    cached = command(cache, sku, epoch, "get")
    if cached is not None:
        return int(cached), "CACHE"
    rows = sql(db, """SELECT m.warehouse,u.units FROM warehouse_view_member m
                     LEFT JOIN warehouse_view_units u USING (sku,epoch,warehouse)
                     WHERE m.sku=%s AND m.epoch=%s""", (sku,epoch))
    if not rows or any(value is None for _, value in rows):
        raise UnconfirmedStock("version no longer available; retry on current version")
    total = sum(value for _,value in rows)
    before_fill()
    admitted = command(cache, sku, epoch, "fill", total, 60)
    return total, "CACHED" if admitted else "NOT_CACHED"


def collect(db, cache, sku, retired, *, before_commit=lambda: None):
    """Retire one version at a time; use current primary under lock as the upper bound."""
    db.begin()
    try:
        row = sql(db, "SELECT epoch FROM warehouse_view_version WHERE sku=%s FOR UPDATE", (sku,))
        if not row or retired >= row[0][0]:
            db.rollback()
            return "NOT_RETIRED"
        # Advance only past the requested retired version. If SQL fails after
        # fencing, a retry can finish deleting rows without re-enabling cache fills.
        command(cache, sku, retired+1, "retire", key_epoch=retired)
        sql(db, "DELETE FROM warehouse_view_units WHERE sku=%s AND epoch=%s", (sku,retired))
        sql(db, "DELETE FROM warehouse_view_member WHERE sku=%s AND epoch=%s", (sku,retired))
        before_commit()
        db.commit()
        return "COLLECTED"
    except BaseException:
        db.rollback()
        raise


def activate_cache(db, cache, sku):
    """Initialize or advance after a known cache reset; never infer from a reader epoch."""
    db.begin()
    try:
        rows = sql(db, "SELECT epoch FROM warehouse_view_version WHERE sku=%s FOR UPDATE", (sku,))
        if not rows:
            raise UnconfirmedStock("no current version")
        epoch, = rows[0]
        command(cache, sku, epoch, "retire", key_epoch=epoch-1)
        db.commit()
    except BaseException:
        db.rollback()
        raise
