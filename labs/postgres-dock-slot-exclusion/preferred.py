"""Initial booking only. Lock in database order, choose in the caller's preference order."""
from bays import _allocate, _record
from booking import command_payload


def book_first(db, request_id, booking_id, docks, start, end, *, width):
    """Return (outcome, original revision, selected dock, original bay numbers)."""
    if not isinstance(docks, (list, tuple)) or not docks:
        raise ValueError("ordered candidate docks required")
    order = list(docks)
    if not all(isinstance(d, str) and d.strip() for d in order) or len(set(order)) != len(order):
        raise ValueError("invalid or duplicate candidate")
    if type(width) is not int or width not in (1, 2):
        raise ValueError("one or two bays required")
    payload, start, end = command_payload(request_id, "book", booking_id, 0, order[0], start, end)
    del payload["dock"]
    payload.update(action="book_first", docks=order, width=width)

    def choose():
        # Match transfer's lock order even if a driver prefers B over A. A lock
        # timeout is a transaction failure, never evidence that the dock is full.
        locked = db.execute("""
            SELECT dock FROM fixed.dock WHERE dock=ANY(%s::text[])
            ORDER BY dock COLLATE "C" FOR NO KEY UPDATE
        """, (order,)).fetchall()
        if len(locked) != len(order):
            raise ValueError("unconfigured candidate")
        denied = "NO_LAYOUT"
        for dock in order:
            # A new statement after the wait sees the winner. Reuse the same
            # approved layouts, maintenance exclusions and reservation ID rules.
            result = _allocate(db, "book", booking_id, 0, dock, start, end, width, None)
            if result[0] == "NO_LAYOUT":
                continue
            if result[0] == "OCCUPIED":
                denied = "OCCUPIED"
                continue
            if result[0] == "BOOKED":
                db.execute("INSERT INTO fixed.choice(request_id,dock) VALUES (%s,%s)",
                           (request_id, dock))
            return result  # ID_USED is final, too. Never create a second reservation.
        return denied, None, None

    # _record owns the same request namespace as assign, maintain and transfer.
    # Read the original choice before commit, including on replay after a move.
    with db.transaction():
        outcome, version, bays = _record(db, request_id, payload, choose)
        dock = None
        if outcome == "BOOKED":
            row = db.execute("SELECT dock FROM fixed.choice WHERE request_id=%s",
                             (request_id,)).fetchone()
            if row is None:
                raise RuntimeError("missing original dock, reconcile the receipt")
            dock = row[0]
        return outcome, version, dock, bays
