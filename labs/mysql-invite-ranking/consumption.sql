WITH coverage AS (
    SELECT COUNT(*) = 2 AS ready
    FROM monthly_source_ready
    WHERE inviter = %(inviter)s AND month_start = %(month)s
), totals AS (
    SELECT i.invitee, COALESCE(SUM(e.spent_cent), 0) AS spent_cent,
           COALESCE(SUM(e.credit_cent), 0) AS credit_cent
    FROM invitation i
    LEFT JOIN paid_event e
      ON e.inviter = i.inviter AND e.invitee = i.invitee
      AND e.paid_at_utc >= %(start)s AND e.paid_at_utc < %(stop)s
    WHERE i.inviter = %(inviter)s
    GROUP BY i.invitee
), classified AS (
    SELECT invitee, spent_cent, credit_cent,
           CASE WHEN spent_cent > 0 THEN 'SPENT'
                WHEN ready THEN 'UNSPENT' ELSE 'PENDING' END AS spend_status
    FROM totals CROSS JOIN coverage
), filtered AS (
    SELECT * FROM classified
    WHERE %(status)s IS NULL OR spend_status = %(status)s
), page_count AS (
    SELECT COUNT(*) AS total FROM filtered
), page_rows AS (
    SELECT * FROM filtered
    ORDER BY credit_cent DESC, invitee DESC
    LIMIT %(size)s OFFSET %(offset)s
)
SELECT page_count.total, coverage.ready, p.invitee, p.spent_cent, p.credit_cent, p.spend_status
FROM page_count CROSS JOIN coverage
LEFT JOIN page_rows p ON TRUE
ORDER BY p.credit_cent DESC, p.invitee DESC
