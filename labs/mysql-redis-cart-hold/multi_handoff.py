"""A single InnoDB checkout transaction for multiple already-reserved SKUs."""
from hold import live, lock_stock, now_ms, validate_ids
from verify import execute, tx


def normalized(lines):
    payload = tuple(sorted(tuple(line) for line in lines))
    if not 1 <= len(payload) <= 20:
        raise ValueError("expected 1–20 items")
    for sku, hold, revision, qty in payload:
        validate_ids(sku, hold, revision, qty)
        if qty > 1000:
            raise ValueError("too many units")
    if len({line[0] for line in payload}) != len(payload):
        raise ValueError("duplicate SKU")
    return payload


def submit(conn, member, request, lines):
    validate_ids(member)
    if not isinstance(request, bytes) or not 1 <= len(request) <= 64:
        raise ValueError("invalid request key")
    payload = normalized(lines)
    with tx(conn):
        if not execute(conn, "SELECT member_id FROM checkout_member WHERE member_id=%s FOR UPDATE", (member,)):
            raise ValueError("unknown member")
        receipt = execute(conn, """
            SELECT order_id FROM multi_order WHERE member_id=%s AND request_id=%s FOR UPDATE
        """, (member, request))
        if receipt:
            oid, = receipt[0]
            saved = execute(conn, """
                SELECT sku,hold_id,revision,qty FROM multi_order_line WHERE order_id=%s ORDER BY sku
            """, (oid,))
            return ("REPLAY", oid) if tuple(saved) == payload else ("KEY_CONFLICT", None)
        # Exact primary-key locking in sorted SKU order, independent of client display order.
        for sku, _, _, _ in payload:
            lock_stock(conn, sku)
        current = [live(conn, sku, member) for sku, *_ in payload]
        stamp = now_ms(conn)
        for (sku, hold, revision, qty), found in zip(payload, current):
            if not found or found[0] != hold:
                return "NO_LIVE_HOLD", sku
            if found[3] <= stamp:
                return "EXPIRED", sku
            if (found[1], found[2]) != (qty, revision):
                return "QUOTE_CHANGED", sku
        with conn.cursor() as cur:
            cur.execute("INSERT INTO multi_order(member_id,request_id) VALUES(%s,%s)", (member, request))
            oid = cur.lastrowid
            for sku, hold, revision, qty in payload:
                cur.execute("INSERT INTO multi_order_line VALUES(%s,%s,%s,%s,%s,%s)",
                            (oid, sku, member, hold, revision, qty))
                cur.execute("""
                    UPDATE cart_hold SET active=NULL WHERE sku=%s AND member_id=%s AND hold_id=%s AND active=1
                """, (sku, member, hold))
                if cur.rowcount != 1:
                    raise RuntimeError("hold ownership changed during checkout")
        return "TRANSFERRED", oid
