"""Single-bay opt-in waitlist. All writers for a dock must take the same dock row lock."""
from booking import command_payload, record_request


def apply_waitlist(conn, request_id, action, booking_id, revision, dock, start=None, end=None):
    """Join accepts immediate booking or automatic promotion. Withdraw only leaves the queue."""
    if not isinstance(dock, str) or not dock.strip() or action not in ("join", "withdraw", "cancel"):
        raise ValueError("expected a dock and a waitlist action")
    if action == "join":
        payload, start, end = command_payload(request_id, "book", booking_id, revision, dock, start, end)
    else:
        payload, _, _ = command_payload(request_id, "cancel", booking_id, revision, None, start, end)
    payload.update(action=action, dock=dock)

    with conn.transaction():
        if conn.execute("SHOW transaction_isolation").fetchone() != ("read committed",):
            raise ValueError("use READ COMMITTED")
        # Keep record_request's receipt table in this pool, not the ordinary booking pool.
        conn.execute("SET LOCAL search_path = pg_catalog, standby, pg_temp")
        return record_request(conn, request_id, payload, lambda: _change(
            conn, action, booking_id, revision, dock, start, end))


def _change(conn, action, booking_id, revision, dock, start, end):
    if not conn.execute("SELECT id FROM standby.dock WHERE id=%s FOR UPDATE", (dock,)).fetchone():
        raise ValueError("unknown dock")
    # A new statement after waiting sees the preceding writer's commit. Use one decision time.
    cut, = conn.execute("SELECT clock_timestamp()").fetchone()
    conn.execute("""
        UPDATE standby.reservation SET state='EXPIRED', revision=revision+1
        WHERE dock=%s AND state='WAITING' AND lower(slot)<=%s
    """, (dock, cut))

    if action == "join":
        if start <= cut:
            return "TOO_LATE", None
        row = conn.execute("""
            INSERT INTO standby.reservation (id, dock, slot, state)
            SELECT %s, %s, wanted, CASE WHEN EXISTS (
                SELECT 1 FROM standby.reservation
                WHERE dock=%s AND state='BOOKED' AND slot && wanted
            ) THEN 'WAITING' ELSE 'BOOKED' END
            FROM (SELECT tstzrange(%s, %s, '[)') AS wanted) q
            ON CONFLICT (id) DO NOTHING RETURNING state, revision
        """, (booking_id, dock, dock, start, end)).fetchone()
        return row or ("ID_USED", None)

    waiting = action == "withdraw"
    row = conn.execute("""
        UPDATE standby.reservation SET state=%s, revision=revision+1
        WHERE id=%s AND dock=%s AND state=%s AND revision=%s AND lower(slot)>%s
        RETURNING state, revision
    """, ("WITHDRAWN" if waiting else "CANCELLED", booking_id, dock,
          "WAITING" if waiting else "BOOKED", revision, cut)).fetchone()
    if not row:
        return "STALE", None
    if not waiting:
        _promote(conn, dock)
    return row


def _promote(conn, dock):
    # Process in registration order. Each UPDATE sees all earlier promotions in this transaction.
    queue = conn.execute("""
        SELECT id FROM standby.reservation WHERE dock=%s AND state='WAITING' ORDER BY ticket
    """, (dock,)).fetchall()
    for booking_id, in queue:
        conn.execute("""
            WITH promoted AS (
                UPDATE standby.reservation AS candidate SET state='BOOKED', revision=revision+1
                WHERE candidate.id=%s AND candidate.state='WAITING'
                AND NOT EXISTS (
                    SELECT 1 FROM standby.reservation AS active
                    WHERE active.dock=candidate.dock AND active.state='BOOKED'
                      AND active.slot && candidate.slot
                )
                RETURNING id, revision
            )
            INSERT INTO standby.promotion_notice (booking, revision)
            SELECT id, revision FROM promoted
        """, (booking_id,))


def mark_seen(conn, dock, booking, revision):
    """After display, on an authorized booking. Never confirms dispatch or delivery."""
    with conn.transaction():
        if conn.execute("SHOW transaction_isolation").fetchone() != ("read committed",):
            raise ValueError("use READ COMMITTED")
        conn.execute("SELECT id FROM standby.dock WHERE id=%s FOR UPDATE", (dock,)).fetchone()
        row = conn.execute("""
            UPDATE standby.promotion_notice n SET seen_at=clock_timestamp()
            FROM standby.unread_promotion u
            WHERE u.dock=%s AND u.booking=%s AND u.revision=%s
              AND (n.booking, n.revision) = (u.booking, u.revision)
            RETURNING n.booking
        """, (dock, booking, revision)).fetchone()
        return row is not None
