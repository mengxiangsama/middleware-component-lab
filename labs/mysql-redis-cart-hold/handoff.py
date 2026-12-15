"""Move a cart hold to an order reservation; this same-DB example covers one SKU."""
from hold import live, lock_stock, now_ms, validate_ids
from verify import execute, tx


def transfer_locked(conn, sku, member, request, hold, revision, qty):
    """Internal routine; caller already holds SKU lock and owns the transaction."""
    previous = execute(conn, """
        SELECT order_id,hold_id,revision,qty FROM order_reservation
        WHERE sku=%s AND member_id=%s AND request_id=%s FOR UPDATE
    """, (sku, member, request))
    if previous:
        oid, *fingerprint = previous[0]
        return ("REPLAY", oid) if tuple(fingerprint) == (hold, revision, qty) else ("KEY_CONFLICT", None)
    current = live(conn, sku, member)
    if not current or current[0] != hold:
        return "NO_LIVE_HOLD", None
    if current[3] <= now_ms(conn):
        return "EXPIRED", None
    if (current[1], current[2]) != (qty, revision):
        return "QUOTE_CHANGED", None
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO order_reservation(sku,member_id,request_id,hold_id,revision,qty)
            VALUES(%s,%s,%s,%s,%s,%s)
        """, (sku, member, request, hold, revision, qty))
        oid = cur.lastrowid
        cur.execute("""
            UPDATE cart_hold SET active=NULL WHERE sku=%s AND member_id=%s AND hold_id=%s AND active=1
        """, (sku, member, hold))
        if cur.rowcount != 1:
            raise RuntimeError("hold ownership changed")
    # free_qty is untouched: this is a change in owner of the same units.
    return "TRANSFERRED", oid


def transfer(conn, sku, member, request, hold, revision, qty):
    validate_ids(sku, member, hold, revision, qty)
    if qty > 1000 or not isinstance(request, bytes) or not 1 <= len(request) <= 64:
        raise ValueError("invalid request")
    with tx(conn):
        lock_stock(conn, sku)
        return transfer_locked(conn, sku, member, request, hold, revision, qty)
