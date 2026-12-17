"""Versioned full warehouse snapshots for one SKU and one sales scope."""
from warehouse_reader import UnconfirmedStock
from verify import sql


def publish(db, sku, expected, counts, *, staged=lambda: None):
    """One writer transaction, never change previously published version rows."""
    if not counts or any(type(n) is not int or n < 0 for n in counts.values()):
        raise ValueError("empty or invalid roster")
    db.begin()
    try:
        root = sql(db, "SELECT epoch FROM warehouse_view_version WHERE sku=%s FOR UPDATE", (sku,))
        if root != ((expected,),):
            db.rollback()
            return False
        epoch = expected + 1
        for warehouse, units in sorted(counts.items()):
            sql(db, "INSERT INTO warehouse_view_member VALUES(%s,%s,%s)", (sku, epoch, warehouse))
            sql(db, "INSERT INTO warehouse_view_units VALUES(%s,%s,%s,%s)", (sku, epoch, warehouse, units))
        sql(db, "UPDATE warehouse_view_version SET epoch=%s WHERE sku=%s", (epoch, sku))
        staged()
        db.commit()
        return True
    except BaseException:
        db.rollback()
        raise


def current(db, sku):
    rows = sql(db, "SELECT epoch FROM warehouse_view_version WHERE sku=%s", (sku,))
    if not rows:
        raise UnconfirmedStock("missing active roster version")
    return rows[0][0]


def total_at(db, cache, sku, epoch, *, ttl=60):
    """Call current on the primary once per request, then keep that epoch."""
    key = f"stock:roster:{sku}:{epoch}"
    hit = cache.get(key)
    if hit is not None:
        return int(hit)
    rows = sql(db, """SELECT m.warehouse,u.units FROM warehouse_view_member m
        LEFT JOIN warehouse_view_units u USING(sku,epoch,warehouse)
        WHERE m.sku=%s AND m.epoch=%s ORDER BY m.warehouse""", (sku, epoch))
    if not rows or any(units is None for _, units in rows):
        raise UnconfirmedStock("incomplete roster snapshot")
    total = sum(units for _, units in rows)
    cache.set(key, total, nx=True, ex=ttl)
    return total
