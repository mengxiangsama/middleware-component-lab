"""Minimal same-MySQL checkout/expiry transactions for one coupon and one SKU."""
from verify import execute, tx


class InconsistentReservation(Exception):
    """Roll back and reconcile; a paid/closed order is handled separately."""


class CannotReserve(Exception):
    pass


def change(conn, statement, args):
    with conn.cursor() as cur:
        return cur.execute(statement, args)


def order_locked(conn, order_id):
    rows = execute(conn, """
        SELECT member_id,coupon_id,coupon_generation,sku_id,units,deadline,status
        FROM mall_order WHERE id=%s FOR UPDATE
    """, (order_id,))
    return rows[0] if rows else None


def reserve(conn, order_id, clock):
    # A pre-created DRAFT stands in for a validated server-side quote.
    with tx(conn):
        order = order_locked(conn, order_id)
        if not order or order[-1] != "DRAFT":
            return "NOT_DRAFT"
        member, coupon, _, sku, units, deadline, _ = order
        rows = execute(conn, """
            SELECT state,generation,expires_at FROM user_coupon
            WHERE id=%s AND member_id=%s FOR UPDATE
        """, (coupon, member))
        now = clock()  # Sample trusted time after waiting for the coupon row.
        if not rows or rows[0][0] != "FREE" or not now < min(rows[0][2], deadline):
            return "COUPON_OR_DEADLINE_INELIGIBLE"
        generation = rows[0][1]
        if change(conn, """
            UPDATE user_coupon SET state='HELD',held_order=%s,generation=generation+1
            WHERE id=%s AND member_id=%s AND state='FREE' AND generation=%s AND expires_at>%s
        """, (order_id, coupon, member, generation, now)) != 1:
            raise InconsistentReservation("cannot hold exact coupon")
        if change(conn, """
            UPDATE sku_stock SET available=available-%s WHERE id=%s AND available>=%s
        """, (units, sku, units)) != 1:
            raise CannotReserve("insufficient or missing stock")
        if change(conn, """
            UPDATE mall_order SET status='PENDING',coupon_generation=%s WHERE id=%s AND status='DRAFT'
        """, (generation + 1, order_id)) != 1:
            raise InconsistentReservation("order changed")
        return "RESERVED"


def close_expired(conn, order_id, clock, *, before_commit=None):
    with tx(conn):
        order = order_locked(conn, order_id)
        if not order:
            return "NOT_FOUND"
        member, coupon, generation, sku, units, deadline, status = order
        if status == "CLOSED":
            return "ALREADY_CLOSED"
        if status == "PAYMENT_UNKNOWN":
            return "PAYMENT_REVIEW"
        if status != "PENDING" or clock() < deadline:
            return "NOT_ELIGIBLE"
        # Roll back every write on mismatch. FREE does not mean a past-expiry
        # coupon can be used again: reserve() still checks the original deadline.
        if change(conn, """
            UPDATE user_coupon SET state='FREE',held_order=NULL
            WHERE id=%s AND member_id=%s AND state='HELD' AND held_order=%s AND generation=%s
        """, (coupon, member, order_id, generation)) != 1:
            raise InconsistentReservation("coupon does not belong to this reservation")
        if change(conn, "UPDATE sku_stock SET available=available+%s WHERE id=%s",
                  (units, sku)) != 1:
            raise InconsistentReservation("missing stock")
        if change(conn, """
            UPDATE mall_order SET status='CLOSED' WHERE id=%s AND status='PENDING'
        """, (order_id,)) != 1:
            raise InconsistentReservation("order changed")
        if before_commit:
            before_commit()
        return "CLOSED"
