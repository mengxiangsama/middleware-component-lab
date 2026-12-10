-- Parameters: fact source, inclusive UTC epoch milliseconds, exclusive UTC epoch milliseconds.
-- Only known effective-time facts. Missing effective times are reconciled separately.
WITH dated AS (
    SELECT DATE(CONVERT_TZ(TIMESTAMPADD(MICROSECOND, effective_utc_ms * 1000,
                                       '1970-01-01 00:00:00.000000'), '+00:00', '+08:00')) AS business_day,
           movement_kind,amount_cent
    FROM money_movement
    WHERE source_scope=%s AND result_state='SUCCESS'
      AND effective_utc_ms >= %s AND effective_utc_ms < %s
)
SELECT business_day,
       SUM(CASE WHEN movement_kind='CAPTURE' THEN 1 ELSE 0 END) AS captures,
       SUM(CASE WHEN movement_kind='CAPTURE' THEN amount_cent ELSE 0 END) AS gross_cent,
       SUM(CASE WHEN movement_kind='REFUND' THEN 1 ELSE 0 END) AS refunds,
       SUM(CASE WHEN movement_kind='REFUND' THEN amount_cent ELSE 0 END) AS refunded_cent
FROM dated
GROUP BY business_day ORDER BY business_day;
