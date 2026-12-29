"""Hold net metrics if a selected refund cannot be ordered after payment."""
from net_rolling import QUERY, parameters

# Local business time in a single fixed offset (UTC+08), to microseconds.
DDL = """
CREATE TABLE payment_clock(order_id VARCHAR PRIMARY KEY, paid_at TIMESTAMP NOT NULL);
CREATE TABLE refund_clock(refund_id VARCHAR PRIMARY KEY, refunded_at TIMESTAMP NOT NULL);
"""

TIMED = f"""
WITH daily AS ({QUERY}), suspect AS (
    SELECT p.paid_day, r.refund_id, r.refund_day, CAST(t.refunded_at AS DATE) AS clock_day
    FROM refund_fact r
    JOIN payment_order p ON p.order_id = r.order_id
    LEFT JOIN payment_clock c ON c.order_id = p.order_id
    LEFT JOIN refund_clock t ON t.refund_id = r.refund_id
    WHERE r.state = 'SUCCESS' AND p.status = 'PAID'
      AND (p.paid_day = r.refund_day OR CAST(? AS BOOLEAN))
      AND (CAST(c.paid_at AS DATE) IS DISTINCT FROM p.paid_day
        OR CAST(t.refunded_at AS DATE) IS DISTINCT FROM r.refund_day
        OR t.refunded_at <= c.paid_at)
), holds AS (
    SELECT d.as_of, list(s.refund_id ORDER BY s.refund_id) AS ids
    FROM daily d JOIN suspect s ON s.paid_day BETWEEN d.as_of - 6 AND d.as_of
        AND (s.refund_day <= d.through_day
             OR (CAST(? AS BOOLEAN) AND s.clock_day <= d.through_day))
    GROUP BY d.as_of
)
SELECT d.* REPLACE (
    CASE WHEN h.ids IS NULL THEN net_orders END AS net_orders,
    CASE WHEN h.ids IS NULL THEN net_cents END AS net_cents,
    CASE WHEN h.ids IS NULL THEN net_buyers END AS net_buyers,
    CASE WHEN h.ids IS NULL THEN net_multi_order_buyers END AS net_multi_order_buyers,
    CASE WHEN h.ids IS NULL THEN net_repeat_day_buyers END AS net_repeat_day_buyers
), coalesce(h.ids, []::VARCHAR[]) AS pending_time_refunds
FROM daily d LEFT JOIN holds h USING (as_of)
ORDER BY d.as_of
"""


def timed_report(db, first, last, review_day=None, *, include_cross_day=False, audit_cutoff=False):
    """Same columns as report(), then the sorted IDs needing time reconciliation."""
    if type(include_cross_day) is not bool:
        raise ValueError("include_cross_day must be a boolean")
    if type(audit_cutoff) is not bool:
        raise ValueError("audit_cutoff must be a boolean")
    # Retrospective only: a later posting can contradict an earlier cutoff.
    args = [*parameters(first, last, review_day), include_cross_day or audit_cutoff, audit_cutoff]
    return db.execute(TIMED, args).fetchall()
