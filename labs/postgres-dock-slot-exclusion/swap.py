"""Exchange two active reservations; optionally persist a durable two-booking receipt."""
from datetime import timezone

from psycopg.errors import ExclusionViolation
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb


def booking_pair(first, second):
    pair = (first, second)
    for key, revision in pair:
        if (not isinstance(key, str) or not key or key != key.strip() or "\0" in key
                or type(revision) is not int or not 0 < revision < 2**63):
            raise ValueError("booking ID and positive revision required")
    if first[0] == second[0]:
        raise ValueError("two distinct booking IDs required")
    return sorted(pair)


def idle_connection(conn):
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("use an idle autocommit connection; the function owns its transaction")


def change(conn, expected):
    rows = conn.execute("""
        SELECT id, dock, slot, revision, cancelled
        FROM dock_swap_slot WHERE id IN (%s, %s)
        ORDER BY id FOR UPDATE
    """, tuple(expected)).fetchall()
    if len(rows) != 2 or any(row[4] or row[3] != expected[row[0]] for row in rows):
        return {"outcome": "STALE"}
    a, b = rows
    if a[1] != b[1]:
        return {"outcome": "DIFFERENT_DOCK"}
    conn.execute("SET CONSTRAINTS swap_no_overlap DEFERRED")
    conn.execute("UPDATE dock_swap_slot SET slot=%s, revision=revision+1 WHERE id=%s",
                 (b[2], a[0]))
    conn.execute("UPDATE dock_swap_slot SET slot=%s, revision=revision+1 WHERE id=%s",
                 (a[2], b[0]))
    conn.execute("SET CONSTRAINTS swap_no_overlap IMMEDIATE")
    # Capture the actual final rows, in UTC, not a later view of the schedule.
    result = conn.execute("""
        SELECT id, dock, lower(slot), upper(slot), revision
        FROM dock_swap_slot WHERE id IN (%s, %s) ORDER BY id
    """, tuple(expected)).fetchall()
    return {"outcome": "SWAPPED", "bookings": [
        {"id": key, "dock": dock, "start_utc": start.astimezone(timezone.utc).isoformat(),
         "end_utc": end.astimezone(timezone.utc).isoformat(), "revision": revision}
        for key, dock, start, end, revision in result
    ]}


def attempt(conn, expected):
    # Nested under the receipt writer, this is a savepoint. Named business
    # failure can be recorded, but unexpected database errors abort everything.
    try:
        with conn.transaction():
            return change(conn, expected)
    except ExclusionViolation as error:
        if error.diag.constraint_name != "swap_no_overlap":
            raise
        return {"outcome": "OCCUPIED"}


def swap(conn, first, second):
    """Legacy status-only call. Do not use for an API that promises replayable receipts."""
    pair = booking_pair(first, second)
    idle_connection(conn)
    return attempt(conn, dict(pair))["outcome"]


def swap_with_receipt(conn, request_id, first, second):
    """Canonicalize the pair and return the original outcome on exact replay."""
    pair = booking_pair(first, second)
    if not isinstance(request_id, str) or not request_id or request_id != request_id.strip() or "\0" in request_id:
        raise ValueError("request ID required")
    payload = [[key, revision] for key, revision in pair]
    idle_connection(conn)
    with conn.transaction():
        if conn.execute("SHOW transaction_isolation").fetchone() != ("read committed",):
            raise ValueError("receipt example requires READ COMMITTED")
        result = conn.execute("""
            INSERT INTO dock_swap_request (request_id, pair)
            VALUES (%s, %s)
            ON CONFLICT (request_id) DO NOTHING RETURNING request_id
        """, (request_id, Jsonb(payload))).fetchone()
        if result is None:
            # A separate statement can read the competing transaction after ON CONFLICT waits.
            prior_pair, decision = conn.execute("""
                SELECT pair, decision FROM dock_swap_request WHERE request_id=%s
            """, (request_id,)).fetchone()
            if decision is None:
                raise RuntimeError("incomplete swap receipt")
            return decision if prior_pair == payload else {"outcome": "KEY_CONFLICT"}
        decision = attempt(conn, dict(pair))
        updated = conn.execute("""
            UPDATE dock_swap_request SET decision=%s WHERE request_id=%s
        """, (Jsonb(decision), request_id))
        if updated.rowcount != 1:
            raise RuntimeError("swap requires one durable receipt")
        return decision
