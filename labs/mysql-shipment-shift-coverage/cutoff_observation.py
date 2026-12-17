"""Bound a primary's fresh consistent read and retain it separately from live coverage."""
from pymysql.constants.SERVER_STATUS import SERVER_STATUS_IN_TRANS
from pymysql.err import IntegrityError


def evidence(rows):
    """Rows belong to the same immutable shift identity and trusted clock epoch."""
    proven = set()
    for due, lo, hi, count in rows:
        if hi < due and count is not None:
            proven.add("VISIBLE_BY_DUE")
        if lo > due and count is None:
            proven.add("MISSING_AT_DUE")
    if len(proven) > 1:
        return "INCONSISTENT_EVIDENCE"
    return next(iter(proven), "INDETERMINATE")


def observe(db, request_id, warehouse, start, revision, *, after_select=lambda: None):
    if not db.get_autocommit() or db.server_status & SERVER_STATUS_IN_TRANS:
        raise ValueError("requires a dedicated primary connection in autocommit")
    key = (warehouse, start, revision)
    with db.cursor() as cur:
        def saved():
            cur.execute("""SELECT warehouse,shift_start,input_revision,due_at,before_read,after_read,observed_count
                           FROM shift_observation WHERE request_id=%s""", (request_id,))
            old = cur.fetchone()
            if old and old[:3] != key:
                raise ValueError("audit request ID reused for a different shift")
            return old[3:] if old else None

        old = saved()
        if old is not None:
            return old
        cur.execute("SELECT UTC_TIMESTAMP(6)")
        lo, = cur.fetchone()
        cur.execute("""SELECT p.due_at,r.unmatched_count
             FROM shift_plan p LEFT JOIN shift_receipt r USING(warehouse,shift_start,input_revision)
             WHERE p.warehouse=%s AND p.shift_start=%s AND p.input_revision=%s""", key)
        row = cur.fetchone()
        if row is None:
            raise ValueError("shift/revision not planned; absence is not a business result")
        due, count = row
        after_select()
        cur.execute("SELECT UTC_TIMESTAMP(6)")
        hi, = cur.fetchone()
        if hi < lo:
            raise ValueError("clock reversed while sampling")
        try:
            cur.execute("INSERT INTO shift_observation VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (request_id, *key, due, lo, hi, count))
        except IntegrityError as exc:
            if exc.args[0] != 1062:
                raise
            return saved()
        return due, lo, hi, count
