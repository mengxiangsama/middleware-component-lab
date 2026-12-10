-- Parameters: start epoch seconds, exclusive end epoch seconds, local start/end dates.
WITH daily AS (
    SELECT DATE(CONVERT_TZ(TIMESTAMPADD(SECOND, paid_epoch_s, '1970-01-01 00:00:00'),
                           '+00:00', '+08:00')) AS day_local,
           COUNT(*) AS paid_count, SUM(amount_cent) AS gross_cent
    FROM payment_fact
    WHERE status='PAID' AND paid_epoch_s >= %s AND paid_epoch_s < %s
    GROUP BY day_local
)
SELECT c.day_local,
       COALESCE(d.paid_count, 0) AS paid_count,
       COALESCE(d.gross_cent, 0) AS gross_cent
FROM date_dim c
LEFT JOIN daily d ON d.day_local = c.day_local
WHERE c.day_local >= %s AND c.day_local < %s
ORDER BY c.day_local;
