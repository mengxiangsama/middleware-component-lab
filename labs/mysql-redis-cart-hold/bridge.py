"""Cross-instance handoff contracts; calls below use separate database connections."""
from typing import NamedTuple

from verify import execute, tx


class Fence(NamedTuple):
    hold_id: int
    operation: bytes
    member: int
    qty: int


def inventory_row(c, hold_id):
    rows = execute(c, "SELECT member, qty, expires_ms, state, op FROM reserved WHERE hold_id=%s FOR UPDATE", (hold_id,))
    if not rows:
        raise ValueError("unknown hold")
    return rows[0]


def now(c):
    return int(execute(c, "SELECT FLOOR(UNIX_TIMESTAMP(CURRENT_TIMESTAMP(3))*1000)")[0][0])


def prepare(c, f):
    with tx(c):
        member, qty, expiry, state, op = inventory_row(c, f.hold_id)
        if (member, qty) != (f.member, f.qty):
            return "CONFLICT"
        if state in ("FENCED", "ORDER") and f.operation == op:
            return "PREPARED"
        if state != "CART" or expiry <= now(c):
            return "DENIED"
        execute(c, "UPDATE reserved SET state='FENCED', op=%s WHERE hold_id=%s", (f.operation, f.hold_id))
        return "PREPARED"


def sweep(c, hold_id):
    with tx(c):
        _, _, expiry, state, _ = inventory_row(c, hold_id)
        if state != "CART" or expiry > now(c):
            return False
        execute(c, "UPDATE reserved SET state='FREE' WHERE hold_id=%s", (hold_id,))
        return True


def decide(c, f, wanted):
    if wanted not in ("COMMIT", "ABORT"):
        raise ValueError("invalid terminal decision")
    # Caller has an authenticated prepare receipt for the exact operation and payload.
    with tx(c):
        execute(c, """
            INSERT INTO verdict(op,hold_id,member,qty,decision) VALUES(%s,%s,%s,%s,'PENDING')
            ON DUPLICATE KEY UPDATE op=verdict.op
        """, (f.operation, f.hold_id, f.member, f.qty))
        row = execute(c, "SELECT hold_id,member,qty,decision FROM verdict WHERE op=%s FOR UPDATE", (f.operation,))[0]
        if row[:3] != (f.hold_id, f.member, f.qty):
            return "CONFLICT"
        if row[3] != "PENDING":
            return row[3]
        if wanted == "COMMIT":
            execute(c, "INSERT INTO booked_order VALUES(%s,%s)", (f.operation, f.qty))
        execute(c, "UPDATE verdict SET decision=%s WHERE op=%s", (wanted, f.operation))
        return wanted


def lookup(orders, operation):
    rows = execute(orders, "SELECT hold_id,member,qty,decision FROM verdict WHERE op=%s", (operation,))
    return rows[0] if rows else None


def recovery(inventory, orders, f):
    # On the primary: no row means unknown, not ABORT. Read failures propagate.
    return apply_verdict(inventory, f, lookup(orders, f.operation))


def apply_verdict(inventory, f, row):
    if row is None:
        return "WAIT"
    if row[:3] != (f.hold_id, f.member, f.qty):
        return "CONFLICT"
    if row[3] == "PENDING":
        return "WAIT"
    end = {"COMMIT":"ORDER", "ABORT":"FREE"}[row[3]]
    with tx(inventory):
        member, qty, _, state, op = inventory_row(inventory, f.hold_id)
        if (member, qty, op) != (f.member, f.qty, f.operation):
            return "CONFLICT"
        if state == end:
            return end
        if state != "FENCED":
            raise ValueError("terminal inventory state disagrees with authoritative decision")
        execute(inventory, "UPDATE reserved SET state=%s WHERE hold_id=%s", (end, f.hold_id))
        return end
