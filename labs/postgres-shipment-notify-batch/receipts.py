"""Reconcile a bounded PostgreSQL shipment batch without changing prior receipts."""
from psycopg.pq import TransactionStatus

# Apply once, with the old consumer stopped. Keep the original discrepancy for audit.
MIGRATION = """
ALTER TABLE shipment_pending
    ADD CHECK (parcels > 0),
    ADD COLUMN review_queued integer,
    ADD COLUMN review_posted integer,
    ADD COLUMN approval_ref text,
    ADD CHECK (
        (review_queued IS NULL AND review_posted IS NULL AND approval_ref IS NULL)
        OR
        (review_queued IS NOT NULL AND review_posted IS NOT NULL
         AND review_queued <> review_posted
         AND ((done_at IS NULL AND approval_ref IS NULL)
              OR (done_at IS NOT NULL AND approval_ref IS NOT NULL AND parcels = review_posted)))
    );
ALTER TABLE shipment_local_receipt ADD CHECK (parcels > 0);
CREATE INDEX shipment_ready_id ON shipment_pending(id)
    WHERE done_at IS NULL AND review_queued IS NULL;
"""

CLAIM = """
SELECT id, parcels FROM shipment_pending
WHERE done_at IS NULL AND review_queued IS NULL
ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED
"""
INSERT = """
INSERT INTO shipment_local_receipt(id, parcels)
SELECT id, parcels FROM shipment_pending WHERE id = ANY(%s) ORDER BY id
ON CONFLICT (id) DO NOTHING RETURNING id
"""
READ = """
SELECT id, parcels FROM shipment_local_receipt
WHERE id = ANY(%s) ORDER BY id FOR SHARE
"""


def require_idle(conn):
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("use an idle autocommit connection for each worker")


def process(conn, limit):
    """Return per-ticket results only after the local transaction commits."""
    require_idle(conn)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("batch size must be 1..100")
    results = {}
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        batch = conn.execute(CLAIM, (limit,)).fetchall()
        if batch:
            ids = [i for i, _ in batch]
            created = {row[0] for row in conn.execute(INSERT, (ids,))}
            # A conflicting insert may have committed while INSERT was waiting.
            posted = dict(conn.execute(READ, (ids,)).fetchall())
            if posted.keys() != set(ids):
                raise RuntimeError("missing receipt")
            for ticket, count in batch:
                if posted[ticket] == count:
                    change = conn.execute(
                        "UPDATE shipment_pending SET done_at = clock_timestamp() WHERE id = %s",
                        (ticket,))
                    results[ticket] = "NEW" if ticket in created else "REPLAY"
                else:
                    change = conn.execute(
                        """UPDATE shipment_pending SET review_queued = parcels, review_posted = %s
                           WHERE id = %s""", (posted[ticket], ticket))
                    results[ticket] = "REVIEW"
                if change.rowcount != 1:
                    raise RuntimeError("queue update failed")
    return results


def accept_receipt(conn, ticket, queued, posted, approval):
    """Only for an authorized correction where the original receipt was independently confirmed."""
    require_idle(conn)
    if not isinstance(approval, str) or not approval.strip():
        raise ValueError("approval required")
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        state = conn.execute(
            """SELECT parcels, review_queued, review_posted, approval_ref, done_at IS NOT NULL
               FROM shipment_pending WHERE id = %s FOR UPDATE""", (ticket,)).fetchone()
        receipt = conn.execute(
            "SELECT parcels FROM shipment_local_receipt WHERE id = %s FOR SHARE",
            (ticket,)).fetchone()
        if receipt != (posted,):
            raise ValueError("receipt changed")
        if state == (posted, queued, posted, approval, True):
            result = "REPLAY"
        elif state == (queued, queued, posted, None, False):
            change = conn.execute(
                """UPDATE shipment_pending SET parcels = %s, approval_ref = %s,
                   done_at = clock_timestamp() WHERE id = %s""", (posted, approval, ticket))
            if change.rowcount != 1:
                raise RuntimeError("correction failed")
            result = "CORRECTED"
        else:
            raise ValueError("approval does not match review")
    return result
