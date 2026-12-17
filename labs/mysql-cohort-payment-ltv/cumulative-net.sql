-- One Beijing registration day, D0..last_day (caller validates 0 <= last_day <= 90).
-- UTC DATETIME(3) inputs. Capture seals bind a closed business date; refund seals bind a cutoff.
WITH RECURSIVE args AS (
    SELECT CAST(%(cohort_day)s AS DATE) AS cohort_day,
           CAST(%(as_of_utc)s AS DATETIME(3)) AS cutoff,
           CAST(%(last_day)s AS UNSIGNED) AS last_day
), dates AS (
    SELECT 0 AS day_index, cohort_day AS business_day FROM args
    UNION ALL
    SELECT day_index+1, business_day+INTERVAL 1 DAY FROM dates CROSS JOIN args
    WHERE day_index<last_day
), members AS (
    SELECT member_id, registered_utc
    FROM registrations CROSS JOIN args
    WHERE registered_utc>=TIMESTAMP(cohort_day)-INTERVAL 8 HOUR
      AND registered_utc<TIMESTAMP(cohort_day+INTERVAL 1 DAY)-INTERVAL 8 HOUR
), payments AS (
    SELECT p.stream,p.event_id,p.paid_utc,p.cent,
           DATEDIFF(DATE(p.paid_utc+INTERVAL 8 HOUR),a.cohort_day) AS day_index
    FROM members m JOIN captured_purchase p ON p.member_id=m.member_id
    CROSS JOIN args a
    WHERE p.paid_utc>=m.registered_utc
      AND p.paid_utc<TIMESTAMP(a.cohort_day+INTERVAL (a.last_day+1) DAY)-INTERVAL 8 HOUR
      AND p.paid_utc<a.cutoff
), per_payment AS (
    SELECT p.stream,p.event_id,p.day_index,p.cent,COALESCE(SUM(r.cent),0) AS refunded,
           -- Keep a visible refund even when its timestamp contradicts the payment.
           MAX(CASE WHEN r.confirmed_utc<p.paid_utc THEN 1 ELSE 0 END) AS time_conflict
    FROM payments p CROSS JOIN args a
    LEFT JOIN confirmed_refund r
      ON r.stream=p.stream AND r.original_event_id=p.event_id
     AND r.confirmed_utc<a.cutoff AND r.known_utc<a.cutoff
    GROUP BY p.stream,p.event_id,p.day_index,p.cent
), per_day AS (
    SELECT day_index,SUM(cent) AS gross,SUM(cent-refunded) AS net,SUM(time_conflict=1 OR refunded>cent) AS conflicts
    FROM per_payment GROUP BY day_index
), aligned AS (
    SELECT d.day_index,COALESCE(p.gross,0) AS gross,COALESCE(p.net,0) AS net,
           COALESCE(p.conflicts,0) AS conflicts,
           (SELECT COUNT(*) FROM coverage c WHERE c.business_day=d.business_day)=2
             AND a.cutoff>=TIMESTAMP(d.business_day+INTERVAL 1 DAY)-INTERVAL 8 HOUR AS covered
    FROM dates d CROSS JOIN args a LEFT JOIN per_day p USING (day_index)
), cumul AS (
    SELECT day_index,SUM(gross) OVER prefix AS gross,SUM(net) OVER prefix AS net,
           SUM(conflicts) OVER prefix AS conflicts,MIN(covered) OVER prefix AS covered
    FROM aligned
    WINDOW prefix AS (ORDER BY day_index ROWS UNBOUNDED PRECEDING)
), report AS (
    SELECT c.*,(SELECT COUNT(*) FROM members) AS registered,
           (SELECT COUNT(*) FROM refund_seal s WHERE s.cutoff_utc=a.cutoff)=2 AS refund_ready
    FROM cumul c CROSS JOIN args a
)
SELECT day_index,registered,IF(covered,gross,NULL) AS gross_cumulative_cent,
       CASE WHEN NOT covered OR NOT refund_ready THEN 'PENDING'
            WHEN conflicts>0 THEN 'CHECK_REFUND' ELSE 'READY' END AS net_state,
       IF(covered AND refund_ready AND conflicts=0,net,NULL) AS net_cumulative_cent,
       IF(covered AND refund_ready AND conflicts=0,ROUND(CAST(net AS DECIMAL(30,8))/NULLIF(registered,0),2),NULL)
           AS net_ltv_cent
FROM report ORDER BY day_index
