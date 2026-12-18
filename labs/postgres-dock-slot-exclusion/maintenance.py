"""Plan a fixed loss of shared dock places. Use the same shared connection as booking.apply."""
from booking import command_payload, record_request


def plan(conn, request_id, action, job_id, revision, dock=None, start=None, end=None, places=None):
    """One approved job per ID. Cancellation identifies only the job and its current revision."""
    operation = {"schedule": "book", "revise": "move", "cancel": "cancel"}.get(action)
    payload, start, end = command_payload(request_id, operation, job_id, revision, dock, start, end)
    if action == "cancel":
        if places is not None:
            raise ValueError("cancel without places")
    elif type(places) is not int or not 1 <= places < 2**31:
        raise ValueError("positive integer places required")
    payload.update(action=action, maintenance=payload.pop("booking"), places=places)

    def change():
        if action == "schedule":
            row = conn.execute("""
                INSERT INTO dock_maintenance(id,dock,slot,places)
                VALUES (%s,%s,tstzrange(%s,%s,'[)'),%s)
                ON CONFLICT (id) DO NOTHING RETURNING revision
            """, (job_id, dock, start, end, places)).fetchone()
            return ("PLANNED", row[0]) if row else ("ID_USED", None)
        if action == "revise":
            row = conn.execute("""
                UPDATE dock_maintenance
                SET dock=%s, slot=tstzrange(%s,%s,'[)'), places=%s, revision=revision+1
                WHERE id=%s AND revision=%s AND NOT cancelled RETURNING revision
            """, (dock, start, end, places, job_id, revision)).fetchone()
            return ("REVISED", row[0]) if row else ("STALE", None)
        row = conn.execute("""
            UPDATE dock_maintenance SET cancelled=true, revision=revision+1
            WHERE id=%s AND revision=%s AND NOT cancelled RETURNING revision
        """, (job_id, revision)).fetchone()
        return ("CANCELLED", row[0]) if row else ("STALE", None)

    return record_request(conn, request_id, payload, change)
