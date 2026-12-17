"""Single-dock capacity request. Use an autocommit READ COMMITTED connection."""
from psycopg.errors import CheckViolation


def resize(db, request_id, dock, expected_revision, places):
    """Return (outcome, applied_revision); a rejected request is final for its key."""
    if not request_id or not dock or type(places) is not int or places <= 0:
        raise ValueError("invalid resize request")
    params = (dock, expected_revision, places)
    with db.transaction():
        inserted = db.execute("""INSERT INTO shared.capacity_change_receipt
            (request_id,dock,expected_revision,requested_places) VALUES (%s,%s,%s,%s)
            ON CONFLICT DO NOTHING RETURNING request_id""", (request_id, *params)).fetchone()
        if not inserted:
            old = db.execute("""SELECT dock,expected_revision,requested_places,outcome,applied_revision
                FROM shared.capacity_change_receipt WHERE request_id=%s""", (request_id,)).fetchone()
            return old[3:] if old[:3] == params else ("KEY_CONFLICT", None)
        try:
            with db.transaction():  # rollback the candidate update, not its refusal receipt
                applied = db.execute("""UPDATE shared.dock_capacity SET places=%s, revision=revision+1
                    WHERE dock=%s AND revision=%s RETURNING revision""",
                    (places, dock, expected_revision)).fetchone()
                result = ("RESIZED", applied[0]) if applied else ("UNKNOWN_OR_STALE", None)
        except CheckViolation as error:
            if error.diag.constraint_name != "dock_capacity_change_peak":
                raise
            result = ("EXISTING_BOOKINGS", None)
        db.execute("""UPDATE shared.capacity_change_receipt SET outcome=%s,applied_revision=%s
            WHERE request_id=%s""", (*result, request_id))
        return result
