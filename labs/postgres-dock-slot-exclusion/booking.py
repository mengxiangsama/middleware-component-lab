"""Apply a booking command in a PostgreSQL READ COMMITTED transaction."""
from datetime import timezone

from psycopg.errors import CheckViolation, ExclusionViolation
from psycopg.types.json import Jsonb


def command_payload(request_id, action, booking_id, revision, dock, start, end):
    """Validate identity and action, normalize equal instants for replay across offsets."""
    if action not in ("book", "move", "cancel") or not all(
        isinstance(key, str) and key.strip() for key in (request_id, booking_id)
    ):
        raise ValueError("missing identity or unknown action")
    if type(revision) is not int or not 0 <= revision < 2**63 or (revision == 0) != (action == "book"):
        raise ValueError("book at revision zero, move/cancel at the current positive revision")
    payload = {"action": action, "booking": booking_id, "revision": revision}
    if action == "cancel":
        if any(x is not None for x in (dock, start, end)):
            raise ValueError("cancel by identity and revision only")
    else:
        if not isinstance(dock, str) or not dock.strip() or any(
            t is None or t.utcoffset() is None for t in (start, end)
        ):
            raise ValueError("dock and timestamps with offsets required")
        start, end = (t.astimezone(timezone.utc) for t in (start, end))
        if start >= end:
            raise ValueError("expected a non-empty interval")
        payload.update(dock=dock, start=start.isoformat(), end=end.isoformat())
    return payload, start, end


def apply(conn, request_id, action, booking_id, revision, dock=None, start=None, end=None):
    """Return the original (outcome, revision) for an exact retry, not current availability."""
    payload, start, end = command_payload(request_id, action, booking_id, revision, dock, start, end)
    return record_request(conn, request_id, payload,
                          lambda: _change(conn, action, booking_id, revision, dock, start, end))


def apply_local(conn, request_id, action, booking_id, revision, dock, start, end,
                start_offset=None, end_offset=None, *, dock_zones):
    """Book or move by two wall times. The service supplies the trusted dock-to-zone map."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from booking_time import resolve

    if action not in ("book", "move"):
        raise ValueError("cancel by identity and revision, without local times")
    if not isinstance(dock, str) or dock not in dock_zones:
        raise ValueError("unknown dock")
    if not all(isinstance(t, datetime) for t in (start, end)):
        raise ValueError("expected two local datetimes")
    if any(x is not None and not isinstance(x, timedelta) for x in (start_offset, end_offset)):
        raise ValueError("expected UTC offsets as timedeltas")

    zone = dock_zones[dock]
    first = resolve(start, zone, start_offset)
    last = resolve(end, zone, end_offset)
    # Compare instants, not the two clock displays. Preserve both resolved
    # offsets in the same receipt because timestamptz stores only the instant.
    payload, first, last = command_payload(request_id, action, booking_id, revision,
                                           dock, first, last)
    local = ZoneInfo(zone)
    payload["local"] = {"zone": zone, "start": first.astimezone(local).isoformat(),
                        "end": last.astimezone(local).isoformat()}
    return record_request(conn, request_id, payload,
                          lambda: _change(conn, action, booking_id, revision, dock, first, last))


def record_request(conn, request_id, payload, change):
    """Persist only final decisions. Unexpected database errors roll the claim back too."""
    with conn.transaction():
        claimed = conn.execute("""
            INSERT INTO dock_request (request_id, payload) VALUES (%s, %s)
            ON CONFLICT (request_id) DO NOTHING RETURNING request_id
        """, (request_id, Jsonb(payload))).fetchone()
        if not claimed:
            # A separate READ COMMITTED statement sees the competing commit.
            prior, result, applied = conn.execute("""
                SELECT payload, outcome, applied_revision FROM dock_request WHERE request_id=%s
            """, (request_id,)).fetchone()
            return (result, applied) if prior == payload else ("KEY_CONFLICT", None)

        try:
            # Keep the receipt if a named scheduling rule refuses the change.
            with conn.transaction():
                result, applied = change()
        except ExclusionViolation as error:
            if error.diag.constraint_name != "no_overlap":
                raise
            result, applied = "OCCUPIED", None
        except CheckViolation as error:
            if error.diag.constraint_name != "dock_capacity_peak":
                raise
            result, applied = "OCCUPIED", None

        conn.execute("""
            UPDATE dock_request SET outcome=%s, applied_revision=%s WHERE request_id=%s
        """, (result, applied, request_id))
        return result, applied


def _change(conn, action, booking_id, revision, dock, start, end):
    if action == "book":
        row = conn.execute("""
            INSERT INTO dock_slot (id, dock, slot) VALUES (%s, %s, tstzrange(%s, %s, '[)'))
            ON CONFLICT (id) DO NOTHING RETURNING revision
        """, (booking_id, dock, start, end)).fetchone()
        return ("BOOKED", row[0]) if row else ("ID_USED", None)
    if action == "move":
        row = conn.execute("""
            UPDATE dock_slot SET dock=%s, slot=tstzrange(%s, %s, '[)'), revision=revision+1
            WHERE id=%s AND revision=%s AND NOT cancelled RETURNING revision
        """, (dock, start, end, booking_id, revision)).fetchone()
        return ("MOVED", row[0]) if row else ("STALE", None)
    row = conn.execute("""
        UPDATE dock_slot SET cancelled=true, revision=revision+1
        WHERE id=%s AND revision=%s AND NOT cancelled RETURNING revision
    """, (booking_id, revision)).fetchone()
    return ("CANCELLED", row[0]) if row else ("STALE", None)
