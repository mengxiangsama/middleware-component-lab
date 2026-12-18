"""Exchange two active reservations' time windows on a single dock."""
from psycopg.errors import ExclusionViolation
from psycopg.pq import TransactionStatus


def swap(conn, first, second):
    """first/second are (id, expected_revision); returns SWAPPED, STALE, DIFFERENT_DOCK or OCCUPIED."""
    if first[0] == second[0]:
        raise ValueError("two distinct booking IDs required")
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("use an idle autocommit connection; the function owns its transaction")

    try:
        with conn.transaction():
            rows = conn.execute("""
                SELECT id, dock, slot, revision, cancelled
                FROM dock_swap_slot WHERE id IN (%s, %s)
                ORDER BY id FOR UPDATE
            """, (first[0], second[0])).fetchall()
            expected = dict((first, second))
            if len(rows) != 2 or any(row[4] or row[3] != expected[row[0]] for row in rows):
                return "STALE"
            a, b = rows
            if a[1] != b[1]:
                return "DIFFERENT_DOCK"
            conn.execute("SET CONSTRAINTS swap_no_overlap DEFERRED")
            conn.execute("UPDATE dock_swap_slot SET slot=%s, revision=revision+1 WHERE id=%s",
                         (b[2], a[0]))
            conn.execute("UPDATE dock_swap_slot SET slot=%s, revision=revision+1 WHERE id=%s",
                         (a[2], b[0]))
            conn.execute("SET CONSTRAINTS swap_no_overlap IMMEDIATE")
    except ExclusionViolation as error:
        if error.diag.constraint_name != "swap_no_overlap":
            raise
        return "OCCUPIED"
    return "SWAPPED"
