"""Assign one approved bay or pair for the full interval. Use a dedicated READ COMMITTED connection."""
from psycopg.types.json import Jsonb

from booking import command_payload


def assign(db, request_id, action, booking_id, revision, dock, start=None, end=None, *, width=None):
    """Return (outcome, applied revision, original bay numbers). Moves keep dock and width."""
    if not isinstance(dock, str) or not dock.strip():
        raise ValueError("dock required")
    if action == "book":
        if type(width) is not int or width not in (1, 2):
            raise ValueError("one or two bays required")
    elif width is not None:
        raise ValueError("width is fixed at booking")
    payload, start, end = command_payload(request_id, action, booking_id, revision,
                                          None if action == "cancel" else dock, start, end)
    payload.update(dock=dock, width=width)
    with db.transaction():
        if db.execute("SHOW transaction_isolation").fetchone()[0] != "read committed":
            raise ValueError("bay assignment requires READ COMMITTED")
        claimed = db.execute("""
            INSERT INTO fixed.receipt (request_id,payload) VALUES (%s,%s)
            ON CONFLICT (request_id) DO NOTHING RETURNING request_id
        """, (request_id, Jsonb(payload))).fetchone()
        if not claimed:
            prior, outcome, version, bays = db.execute("""
                SELECT payload,outcome,applied_revision,assigned
                FROM fixed.receipt WHERE request_id=%s
            """, (request_id,)).fetchone()
            if prior != payload:
                return "KEY_CONFLICT", None, ()
        else:
            outcome, version, bays = _allocate(db, action, booking_id, revision, dock, start, end, width)
            db.execute("""
                UPDATE fixed.receipt SET outcome=%s,applied_revision=%s,assigned=%s
                WHERE request_id=%s
            """, (outcome, version, bays, request_id))
        return outcome, version, tuple(range(bays.lower, bays.upper)) if bays else ()


def _allocate(db, action, booking_id, revision, dock, start, end, width):
    # Lock first. A separate statement after a wait sees the winner's committed assignment.
    if not db.execute("SELECT 1 FROM fixed.dock WHERE dock=%s FOR NO KEY UPDATE", (dock,)).fetchone():
        raise ValueError("unconfigured dock")

    old = db.execute("""
        SELECT dock,revision,cancelled,bays FROM fixed.reservation WHERE id=%s
    """, (booking_id,)).fetchone()
    if action == "book":
        if old:
            return "ID_USED", None, None
    else:
        if not old or old[:3] != (dock, revision, False):
            return "STALE", None, None
        if action == "cancel":
            row = db.execute("""
                UPDATE fixed.reservation SET cancelled=true, revision=revision+1
                WHERE id=%s AND dock=%s AND revision=%s AND NOT cancelled RETURNING revision,bays
            """, (booking_id, dock, revision)).fetchone()
            return ("CANCELLED", *row) if row else ("STALE", None, None)
        width = old[3].upper - old[3].lower

    candidate = db.execute("""
        SELECT l.bays FROM fixed.layout l
        WHERE l.dock=%s AND upper(l.bays)-lower(l.bays)=%s
          AND NOT EXISTS (
              SELECT 1 FROM fixed.reservation s
              WHERE s.dock=l.dock AND NOT s.cancelled AND s.id<>%s
                AND s.bays && l.bays AND s.slot && tstzrange(%s,%s,'[)')
          )
        ORDER BY lower(l.bays) LIMIT 1
    """, (dock, width, booking_id, start, end)).fetchone()
    if not candidate:
        configured = db.execute("""
            SELECT 1 FROM fixed.layout WHERE dock=%s AND upper(bays)-lower(bays)=%s LIMIT 1
        """, (dock, width)).fetchone()
        return ("OCCUPIED" if configured else "NO_LAYOUT"), None, None
    if action == "book":
        row = db.execute("""
            INSERT INTO fixed.reservation (id,dock,bays,slot) VALUES (%s,%s,%s,tstzrange(%s,%s,'[)'))
            ON CONFLICT (id) DO NOTHING RETURNING revision,bays
        """, (booking_id, dock, candidate[0], start, end)).fetchone()
        return ("BOOKED", *row) if row else ("ID_USED", None, None)
    row = db.execute("""
        UPDATE fixed.reservation SET bays=%s,slot=tstzrange(%s,%s,'[)'),revision=revision+1
        WHERE id=%s AND dock=%s AND revision=%s AND NOT cancelled RETURNING revision,bays
    """, (candidate[0], start, end, booking_id, dock, revision)).fetchone()
    return ("MOVED", *row) if row else ("STALE", None, None)
