"""One same-database gate; roster and receipts are append-only in this example."""
import json

from outbox import stage_dispatch, transaction
from run_lab import read


def stage_with_roster(db, shipment, required):
    """Caller owns the same transaction used to mark dispatch."""
    if not required or len(set(required)) != len(required):
        raise ValueError("required projection identities must be distinct and nonempty")
    if not stage_dispatch(db, shipment):
        return False
    for name in sorted(required):
        read(db, "INSERT INTO dispatch_required_projection VALUES (%s,%s)",
             (f"shipment-dispatched:{shipment}", name))
    return True


def apply_projection(db, name, payload, *, before_receipt=lambda: None):
    """Name comes from the receiver's configuration, never the message."""
    event = json.loads(payload)
    eid, shipment, qty = (event[k] for k in ("event_id", "shipment_id", "quantity"))
    if type(shipment) is not int or type(qty) is not int or qty <= 0 or eid != f"shipment-dispatched:{shipment}":
        raise ValueError("invalid dispatch event")

    def apply():
        # Same source lock as retirement; labels must correspond to actual authorized consumers.
        source = read(db, "SELECT payload FROM shipment_outbox WHERE event_id=%s FOR UPDATE", (eid,))
        if not read(db, "SELECT 1 FROM dispatch_required_projection WHERE event_id=%s AND projection=%s",
                    (eid, name)):
            return "NOT_REQUIRED"
        old = read(db, "SELECT shipment_id,quantity FROM dispatch_projection_receipt "
                   "WHERE event_id=%s AND projection=%s FOR UPDATE", (eid, name))
        if old:
            return "DUPLICATE" if old[0] == (shipment, qty) else "CONFLICT"
        if not source:
            return "SOURCE_MISSING"
        if json.loads(source[0][0]) != event:
            return "SOURCE_CONFLICT"
        read(db, "INSERT INTO dispatch_projection_units VALUES (%s,%s,%s)", (name, shipment, qty))
        before_receipt()
        read(db, "INSERT INTO dispatch_projection_receipt VALUES (%s,%s,%s,%s)", (eid, name, shipment, qty))
        return "APPLIED"

    return transaction(db, apply)


def retire_all(db, eid, *, before_delete=lambda: None):
    def apply():
        source = read(db, "SELECT sent,payload FROM shipment_outbox WHERE event_id=%s FOR UPDATE", (eid,))
        if not source:
            return "REPLAY" if read(db, "SELECT 1 FROM shipment_outbox_history WHERE event_id=%s",
                                    (eid,)) else "UNKNOWN"
        sent, raw = source[0]
        if not sent:
            return "NOT_SENT"
        event = json.loads(raw)
        expected = (event["shipment_id"], event["quantity"])
        names = read(db, "SELECT projection FROM dispatch_required_projection "
                     "WHERE event_id=%s ORDER BY projection FOR UPDATE", (eid,))
        if not names:
            return "ROSTER_MISSING"
        for name, in names:
            row = read(db, "SELECT shipment_id,quantity FROM dispatch_projection_receipt "
                       "WHERE event_id=%s AND projection=%s FOR UPDATE", (eid, name))
            if not row:
                return "WAIT:" + name
            if row[0] != expected:
                return "CONFLICT:" + name
        read(db, "INSERT INTO shipment_outbox_history VALUES (%s,%s)", (eid, raw))
        before_delete()
        read(db, "DELETE FROM shipment_outbox WHERE event_id=%s", (eid,))
        return "ARCHIVED"

    return transaction(db, apply)
