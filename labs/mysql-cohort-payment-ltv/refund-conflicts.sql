-- Drill down CHECK_REFUND for the same cohort, maximum day (0..90) and UTC cutoff.
-- Retain all visible partial refunds before computing a payment's total.
WITH args AS (
    SELECT TIMESTAMP(CAST(%(cohort_day)s AS DATE))-INTERVAL 8 HOUR AS start_utc,
           CAST(%(as_of_utc)s AS DATETIME(3)) AS cutoff,
           CAST(%(last_day)s AS UNSIGNED) AS last_day
), visible AS (
    SELECT p.stream,p.event_id,r.refund_id,p.paid_utc,r.confirmed_utc,r.known_utc,
           r.cent AS refund_cent,p.cent AS paid_cent,
           SUM(r.cent) OVER (PARTITION BY p.stream,p.event_id) AS refunded_cent
    FROM args a
    JOIN registrations m
      ON m.registered_utc>=a.start_utc AND m.registered_utc<a.start_utc+INTERVAL 1 DAY
    JOIN captured_purchase p
      ON p.member_id=m.member_id AND p.paid_utc>=m.registered_utc
     AND p.paid_utc<a.start_utc+INTERVAL (a.last_day+1) DAY AND p.paid_utc<a.cutoff
    JOIN confirmed_refund r
      ON r.stream=p.stream AND r.original_event_id=p.event_id
    WHERE r.confirmed_utc<a.cutoff AND r.known_utc<a.cutoff
)
SELECT stream,event_id,refund_id,paid_utc,confirmed_utc,known_utc,
       refund_cent,paid_cent,refunded_cent,
       confirmed_utc<paid_utc AS time_conflict,refunded_cent>paid_cent AS over_refund
FROM visible
WHERE confirmed_utc<paid_utc OR refunded_cent>paid_cent
ORDER BY paid_utc,stream,event_id,refund_id
