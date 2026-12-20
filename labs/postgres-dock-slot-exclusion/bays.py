"""Assign one approved bay or pair for the full interval. Use a dedicated READ COMMITTED connection."""
from psycopg.types.json import Jsonb

from booking import command_payload


def assign(db, request_id, action, booking_id, revision, dock, start=None, end=None, *, width=None):
    """Return (outcome, applied revision, original bay numbers). Moves keep dock and width."""
    if action == "book":
        if type(width) is not int or width not in (1, 2):
            raise ValueError("one or two bays required")
    elif width is not None:
        raise ValueError("width is fixed at booking")
    return _request(db, request_id, action, booking_id, revision, dock, start, end, width, None)


def maintain(db, request_id, action, job_id, revision, dock, bay, start=None, end=None):
    """Schedule, revise or cancel a closure. The dock and single position cannot change."""
    if type(bay) is not int or not 1 <= bay < 2**31 - 1:
        raise ValueError("a single positive int4 bay with a finite upper bound is required")
    operation = {"schedule": "book", "revise": "move", "cancel": "cancel"}.get(action)
    return _request(db, request_id, operation, job_id, revision, dock, start, end, 1, bay)


def transfer(db, request_id, booking_id, revision, source, target):
    """Move one active truck to a different dock, keeping its time window and width."""
    if not all(isinstance(key, str) and key.strip() for key in (request_id, booking_id, source, target)):
        raise ValueError("request, booking and both docks required")
    if source == target or type(revision) is not int or not 0 < revision < 2**63:
        raise ValueError("transfer needs different docks and the current positive revision")
    payload = dict(action="transfer", booking=booking_id, revision=revision, source=source, target=target)
    return _record(db, request_id, payload,
                   lambda: _transfer(db, booking_id, revision, source, target))


def _transfer(db, booking_id, revision, source, target):
    # Always lock both immutable dock keys in the same order, even on reverse trips.
    locked = db.execute("""
        SELECT dock FROM fixed.dock WHERE dock IN (%s,%s)
        ORDER BY dock COLLATE "C" FOR NO KEY UPDATE
    """, (source, target)).fetchall()
    if len(locked) != 2:
        raise ValueError("unconfigured dock")

    # New statement after waiting. Never derive the replay key from live occupancy.
    old = db.execute("""
        SELECT upper(bays)-lower(bays),lower(slot),upper(slot) FROM fixed.reservation
        WHERE id=%s AND dock=%s AND revision=%s AND kind='truck' AND NOT cancelled
        FOR UPDATE
    """, (booking_id, source, revision)).fetchone()
    if not old:
        return "STALE", None, None
    width, start, end = old
    candidate = _candidate(db, target, booking_id, start, end, width, None)
    if not candidate:
        return "NO_LAYOUT", None, None
    if not candidate[1]:
        return "OCCUPIED", None, None
    row = db.execute("""
        UPDATE fixed.reservation SET dock=%s,bays=%s,revision=revision+1
        WHERE id=%s AND dock=%s AND revision=%s AND kind='truck' AND NOT cancelled
        RETURNING revision,bays
    """, (target, candidate[0], booking_id, source, revision)).fetchone()
    return ("TRANSFERRED", *row) if row else ("STALE", None, None)


def _request(db, request_id, action, booking_id, revision, dock, start, end, width, bay):
    if not isinstance(dock, str) or not dock.strip():
        raise ValueError("dock required")
    payload, start, end = command_payload(request_id, action, booking_id, revision,
                                          None if action == "cancel" else dock, start, end)
    if bay is None:
        payload.update(dock=dock, width=width)  # Keep the vehicle receipt format.
    else:
        payload.update(dock=dock, kind="maintenance", bay=bay)
    return _record(db, request_id, payload,
                   lambda: _allocate(db, action, booking_id, revision, dock, start, end, width, bay))


def _record(db, request_id, payload, change):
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
            outcome, version, bays = change()
            db.execute("""
                UPDATE fixed.receipt SET outcome=%s,applied_revision=%s,assigned=%s
                WHERE request_id=%s
            """, (outcome, version, bays, request_id))
        return outcome, version, tuple(range(bays.lower, bays.upper)) if bays else ()


def _allocate(db, action, booking_id, revision, dock, start, end, width, bay):
    kind = "truck" if bay is None else "maintenance"
    # Lock first. A separate statement after a wait sees the winner's committed assignment.
    if not db.execute("SELECT 1 FROM fixed.dock WHERE dock=%s FOR NO KEY UPDATE", (dock,)).fetchone():
        raise ValueError("unconfigured dock")

    old = db.execute("""
        SELECT dock,revision,cancelled,bays,kind FROM fixed.reservation WHERE id=%s
    """, (booking_id,)).fetchone()
    if action == "book":
        if old:
            return "ID_USED", None, None
    else:
        if not old or old[:3] != (dock, revision, False) or old[4] != kind:
            return "STALE", None, None
        if bay is not None and old[3].lower != bay:
            return "STALE", None, None
        if action == "cancel":
            row = db.execute("""
                UPDATE fixed.reservation SET cancelled=true, revision=revision+1
                WHERE id=%s AND dock=%s AND revision=%s AND kind=%s AND NOT cancelled
                RETURNING revision,bays
            """, (booking_id, dock, revision, kind)).fetchone()
            return ("CANCELLED", *row) if row else ("STALE", None, None)
        width = old[3].upper - old[3].lower

    candidate = _candidate(db, dock, booking_id, start, end, width, bay)
    if not candidate:
        return "NO_LAYOUT", None, None
    if not candidate[1]:
        return "OCCUPIED", None, None
    if action == "book":
        row = db.execute("""
            INSERT INTO fixed.reservation (id,dock,bays,slot,kind)
            VALUES (%s,%s,%s,tstzrange(%s,%s,'[)'),%s)
            ON CONFLICT (id) DO NOTHING RETURNING revision,bays
        """, (booking_id, dock, candidate[0], start, end, kind)).fetchone()
        return ("BOOKED", *row) if row else ("ID_USED", None, None)
    row = db.execute("""
        UPDATE fixed.reservation SET bays=%s,slot=tstzrange(%s,%s,'[)'),revision=revision+1
        WHERE id=%s AND dock=%s AND revision=%s AND kind=%s AND NOT cancelled
        RETURNING revision,bays
    """, (candidate[0], start, end, booking_id, dock, revision, kind)).fetchone()
    return ("MOVED", *row) if row else ("STALE", None, None)


def _candidate(db, dock, booking_id, start, end, width, bay):
    return db.execute("""
        SELECT l.bays, NOT EXISTS (
            SELECT 1 FROM fixed.reservation s
            WHERE s.dock=l.dock AND NOT s.cancelled AND s.id<>%s
              AND s.bays && l.bays AND s.slot && tstzrange(%s,%s,'[)')
        ) AS available
        FROM fixed.layout l
        WHERE l.dock=%s AND upper(l.bays)-lower(l.bays)=%s
          AND (%s::integer IS NULL OR lower(l.bays)=%s)
        ORDER BY available DESC, lower(l.bays) LIMIT 1
    """, (booking_id, start, end, dock, width, bay, bay)).fetchone()
