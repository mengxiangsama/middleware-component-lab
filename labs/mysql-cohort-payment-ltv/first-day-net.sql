-- One completed Beijing registration day; UTC DATETIME(3) inputs.
-- The original payment day is the reporting dimension, not the refund cash day.
WITH args AS (
    SELECT CAST(%(cohort_day)s AS DATE) AS cohort_day,
           CAST(%(as_of_utc)s AS DATETIME(3)) AS cutoff
), bounds AS (
    SELECT TIMESTAMP(cohort_day)-INTERVAL 8 HOUR AS start_utc,
           TIMESTAMP(cohort_day+INTERVAL 1 DAY)-INTERVAL 8 HOUR AS end_utc,
           cutoff, cohort_day
    FROM args
), members AS (
    SELECT member_id, registered_utc FROM registrations CROSS JOIN bounds
    WHERE registered_utc>=start_utc AND registered_utc<end_utc
), first_day_paid AS (
    SELECT p.stream,p.event_id,p.cent,p.paid_utc
    FROM members m JOIN captured_purchase p ON p.member_id=m.member_id
    CROSS JOIN bounds
    WHERE p.paid_utc>=m.registered_utc AND p.paid_utc<end_utc
), by_payment AS (
    SELECT p.stream,p.event_id,p.cent,COALESCE(SUM(r.cent),0) AS refunded,
           -- Keep a visible refund even when its timestamp contradicts the payment.
           MAX(CASE WHEN r.confirmed_utc<p.paid_utc THEN 1 ELSE 0 END) AS time_conflict
    FROM first_day_paid p CROSS JOIN bounds
    LEFT JOIN confirmed_refund r
      ON r.stream=p.stream AND r.original_event_id=p.event_id
     AND r.confirmed_utc<cutoff AND r.known_utc<cutoff
    GROUP BY p.stream,p.event_id,p.cent
), sums AS (
    SELECT COALESCE(SUM(cent),0) AS gross, COALESCE(SUM(cent-refunded),0) AS net,
           COALESCE(SUM(time_conflict=1 OR refunded>cent),0) AS conflicts
    FROM by_payment
), state AS (
    SELECT (SELECT COUNT(*) FROM members) AS registered,
           (SELECT COUNT(*) FROM coverage WHERE business_day=b.cohort_day)=2
             AND b.cutoff>=b.end_utc AS gross_ready,
           (SELECT COUNT(*) FROM refund_seal WHERE cutoff_utc=b.cutoff)=2 AS refund_ready
    FROM bounds b
)
SELECT registered,
       IF(gross_ready,gross,NULL) AS gross_d0_cent,
       CASE WHEN NOT gross_ready OR NOT refund_ready THEN 'PENDING'
            WHEN conflicts>0 THEN 'CHECK_REFUND'
            ELSE 'READY' END AS net_state,
       IF(gross_ready AND refund_ready AND conflicts=0,net,NULL) AS net_d0_cent,
       IF(gross_ready AND refund_ready AND conflicts=0,ROUND(CAST(net AS DECIMAL(30,8))/NULLIF(registered,0),2),NULL)
           AS net_ltv0_cent
FROM state CROSS JOIN sums
