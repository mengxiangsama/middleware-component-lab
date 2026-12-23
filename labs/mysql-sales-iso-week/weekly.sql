-- Input @week_start is the approved Beijing Monday (date).
-- Input payments are already deduplicated globally by payment_id.
-- All day_seal rows and payments are read from the same trusted report revision.
WITH RECURSIVE days(d) AS (
    SELECT CAST(@week_start AS DATE)
    UNION ALL SELECT DATE_ADD(d, INTERVAL 1 DAY) FROM days
    WHERE d < DATE_ADD(@week_start, INTERVAL 6 DAY)
), coverage AS (
    SELECT COUNT(*) AS needed,
           COUNT(CASE WHEN s.status IN ('SEALED','SEALED_EMPTY') THEN 1 END) AS sealed
    FROM days CROSS JOIN expected_source e
    LEFT JOIN day_seal s ON s.business_day=d AND s.source=e.source
), bounds AS (
    -- Convert UTC+08 civil dates to UTC millisecond bounds with integer arithmetic.
    SELECT TIMESTAMPDIFF(SECOND,'1970-01-01',DATE_SUB(CAST(@week_start AS DATETIME),INTERVAL 8 HOUR)) * 1000 AS lo,
           TIMESTAMPDIFF(SECOND,'1970-01-01',
               DATE_SUB(DATE_ADD(CAST(@week_start AS DATETIME), INTERVAL 7 DAY), INTERVAL 8 HOUR)) * 1000 AS hi
), totals AS (
    SELECT COUNT(*) AS payments, COALESCE(SUM(p.amount_minor),0) AS cents,
           COUNT(DISTINCT p.buyer_id) AS buyers
    FROM bounds b JOIN payment p ON p.paid_ms >= b.lo AND p.paid_ms < b.hi
)
SELECT @week_start AS week_start, YEARWEEK(@week_start,3) AS iso_week, needed, sealed,
       IF(needed>0 AND sealed=needed,'READY','INCOMPLETE') AS report_state,
       CASE WHEN needed>0 AND sealed=needed THEN payments END AS payments,
       CASE WHEN needed>0 AND sealed=needed THEN cents END AS cents,
       CASE WHEN needed>0 AND sealed=needed THEN buyers END AS buyers
FROM coverage CROSS JOIN totals;
