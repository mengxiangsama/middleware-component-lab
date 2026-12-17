"""Archive an outbox event only after a named required projection committed it."""
import json

from outbox import transaction
from run_lab import read


def retire(db, event_id, *, before_delete=lambda: None):
    """One local InnoDB transaction. Inbox must be immutable and retained."""
    def apply():
        source = read(db, "SELECT sent,payload FROM shipment_outbox WHERE event_id=%s FOR UPDATE", (event_id,))
        if not source:
            return "REPLAY" if read(db, "SELECT 1 FROM shipment_outbox_history WHERE event_id=%s",
                                    (event_id,)) else "UNKNOWN"
        sent, raw = source[0]
        if not sent:
            return "NOT_SENT"
        event = json.loads(raw)
        receipt = read(db, "SELECT shipment_id,quantity FROM inbox WHERE event_id=%s FOR UPDATE", (event_id,))
        if not receipt:
            return "WAIT_RECEIPT"
        if receipt[0] != (event["shipment_id"], event["quantity"]):
            return "RECEIPT_CONFLICT"
        read(db, "INSERT INTO shipment_outbox_history(event_id,payload) VALUES (%s,%s)", (event_id, raw))
        before_delete()
        read(db, "DELETE FROM shipment_outbox WHERE event_id=%s", (event_id,))
        return "ARCHIVED"

    return transaction(db, apply)
