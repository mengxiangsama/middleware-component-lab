"""A single SKU in one InnoDB database. Call each function on an idle connection."""
from typing import NamedTuple

from verify import execute, tx


class Receipt(NamedTuple):
    hold_id: int
    expected: int
    qty: int
    accepted: int
    expires_ms: int


def lock_stock(conn, sku):
    rows = execute(conn, "SELECT free_qty FROM stock WHERE sku=%s FOR UPDATE", (sku,))
    if not rows:
        raise ValueError("unknown SKU")
    return rows[0][0]


def validate_ids(*values):
    if not all(type(v) is int and 0 < v < 2**63 for v in values):
        raise ValueError("expected positive integer IDs")


def now_ms(conn):
    # Use a new statement after any lock wait. Do not reuse the request's clock.
    return execute(conn, "SELECT FLOOR(UNIX_TIMESTAMP(CURRENT_TIMESTAMP(3))*1000)")[0][0]


def live(conn, sku, member):
    rows = execute(conn, """
        SELECT hold_id,qty,revision,expires_ms FROM cart_hold
        WHERE sku=%s AND member_id=%s AND active=1 FOR UPDATE
    """, (sku, member))
    return rows[0] if rows else None


READ_RECEIPT = """
    SELECT hold_id,expected,target_qty,accepted,expires_ms FROM edit_receipt
    WHERE sku=%s AND member_id=%s AND request_id=%s
"""


def lookup(conn, sku, member, request):
    """Use a fresh primary autocommit read. Absence is inconclusive while a write may be in flight."""
    validate_ids(sku, member)
    if not isinstance(request, bytes) or not 1 <= len(request) <= 64:
        raise ValueError("invalid request ID")
    rows = execute(conn, READ_RECEIPT, (sku, member, request))
    return Receipt(*rows[0]) if rows else None


def change(conn, sku, member, request, hold, expected, qty, *, ttl_ms=60000):
    """Caller authenticates member and assigns stable hold IDs and TTL. Version 0 creates."""
    validate_ids(sku, member, hold)
    if (type(qty) is not int or not 1 <= qty <= 1000
            or type(ttl_ms) is not int or not 1 <= ttl_ms <= 86400000
            or type(expected) is not int or not 0 <= expected < 2**63 - 1
            or not isinstance(request, bytes) or not 1 <= len(request) <= 64):
        raise ValueError("invalid request")
    key = (sku, member, hold)
    with tx(conn):
        free = lock_stock(conn, sku)
        rows = execute(conn, READ_RECEIPT + " FOR UPDATE", (sku, member, request))
        if rows:
            original = Receipt(*rows[0])
            if original[:3] != (hold, expected, qty):
                return "KEY_CONFLICT", None
            return "REPLAY", original

        current = live(conn, sku, member)
        if expected == 0:
            if current or execute(conn, """
                SELECT 1 FROM cart_hold WHERE sku=%s AND member_id=%s AND hold_id=%s FOR UPDATE
            """, key):
                return "HOLD_CONFLICT", None
            delta, deadline = qty, int(now_ms(conn)) + ttl_ms
        else:
            if not current or current[0] != hold:
                return "STALE_HOLD", None
            _, old_qty, revision, deadline = current
            if deadline <= now_ms(conn):
                return "EXPIRED", None
            if revision != expected:
                return "VERSION_CONFLICT", None
            delta = qty - old_qty
        if delta > free:
            return "INSUFFICIENT", None

        result = Receipt(hold, expected, qty, expected + 1, deadline)
        execute(conn, "UPDATE stock SET free_qty=%s WHERE sku=%s", (free - delta, sku))
        if expected == 0:
            execute(conn, """
                INSERT INTO cart_hold(sku,member_id,hold_id,qty,revision,expires_ms)
                VALUES (%s,%s,%s,%s,1,%s)
            """, (*key, qty, deadline))
        else:
            execute(conn, """
                UPDATE cart_hold SET qty=%s,revision=%s
                WHERE sku=%s AND member_id=%s AND hold_id=%s
            """, (qty, result.accepted, *key))
        execute(conn, """
            INSERT INTO edit_receipt VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, (sku, member, request, *result))
        return "ACCEPTED", result


def release_due(conn, sku, member, hold):
    validate_ids(sku, member, hold)
    with tx(conn):
        lock_stock(conn, sku)
        current = live(conn, sku, member)
        if not current or current[0] != hold or current[3] > now_ms(conn):
            return 0
        execute(conn, """
            UPDATE cart_hold SET active=NULL WHERE sku=%s AND member_id=%s AND hold_id=%s
        """, (sku, member, hold))
        execute(conn, "UPDATE stock SET free_qty=free_qty+%s WHERE sku=%s", (current[1], sku))
        return current[1]


# Only a display cache. A refresh request carries no quantity or historical receipt.
DISPLAY = """
if #ARGV == 1 then return redis.call('HDEL', KEYS[1], ARGV[1]) end
if not redis.acl_check_cmd('HPEXPIREAT', KEYS[1], ARGV[3], 'FIELDS', 1, ARGV[1])
    or not redis.acl_check_cmd('HDEL', KEYS[1], ARGV[1]) then return -1 end
redis.call('HSET', KEYS[1], ARGV[1], ARGV[2])
local res = redis.pcall('HPEXPIREAT', KEYS[1], ARGV[3], 'FIELDS', 1, ARGV[1])
if res[1] == 1 or res[1] == 2 then return res[1] end
redis.call('HDEL', KEYS[1], ARGV[1])
return -1
"""


def refresh(conn, redis, sku, member):
    validate_ids(sku, member)
    # Separate transaction AFTER change/release. Serialize cooperating writers for this SKU.
    with tx(conn):
        lock_stock(conn, sku)
        current = live(conn, sku, member)
        args = ["EVAL", DISPLAY, 1, f"cart:view:{member}", sku]
        if current and current[3] > now_ms(conn):
            hold, qty, revision, deadline = current
            args.extend([f"{hold}|{qty}|{revision}", deadline])
            if redis(*args) not in (1, 2):
                raise RuntimeError("check display expiry and refresh again")
        else:
            redis(*args)
