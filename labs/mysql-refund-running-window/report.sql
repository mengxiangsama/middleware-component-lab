WITH timeline AS (
    SELECT seq, effective_at, cents,
           SUM(cents) OVER (
               ORDER BY effective_at, seq
               ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
           ) AS refunded_through_row
    FROM refund_event
    WHERE payment_key = %s AND state = 'SUCCESS'
)
SELECT seq, cents, refunded_through_row
FROM timeline
WHERE (effective_at, seq) > (%s, %s)
ORDER BY effective_at, seq
LIMIT %s;
