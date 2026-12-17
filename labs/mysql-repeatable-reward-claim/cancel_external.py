"""Cancel an authorized intent locally only before its send boundary commits."""
from verify import execute as sql, tx


def cancel(db, operation, decision_id, *, staged=lambda: None):
    """Caller has already verified the approval, its scope and immutable decision."""
    if not isinstance(decision_id, bytes) or not 1 <= len(decision_id) <= 64:
        raise ValueError("missing decision identity")
    with tx(db):
        rows = sql(db, "SELECT state FROM claim_side.intent WHERE operation=%s FOR UPDATE", (operation,))
        if not rows:
            return "NOT_FOUND"
        state, = rows[0]
        if state == "CANCELLED":
            saved = sql(db, "SELECT decision_id FROM claim_side.authorization_void WHERE operation=%s", (operation,))
            if not saved:
                raise ValueError("cancelled operation has no durable decision")
            return "REPLAY_CANCELLED" if saved == ((decision_id,),) else "DECISION_CONFLICT"
        if state != "READY":
            return "RECONCILE_FIRST" if state == "IN_DOUBT" else "ALREADY_DONE"
        sql(db, "INSERT INTO claim_side.authorization_void VALUES (%s,%s)", (operation, decision_id))
        sql(db, "UPDATE claim_side.intent SET state='CANCELLED' WHERE operation=%s", (operation,))
        staged()
        return "CANCELLED"
