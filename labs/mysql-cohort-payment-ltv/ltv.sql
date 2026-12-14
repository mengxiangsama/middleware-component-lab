WITH RECURSIVE
args AS (
 SELECT CAST(%(first_registration)s AS DATE) AS reg_start,
        CAST(%(last_registration_excl)s AS DATE) AS reg_end,
        CAST(%(current_business_day)s AS DATE) AS today,
        CAST(%(max_day_no)s AS UNSIGNED) AS max_day,
        %(same_cohorts)s AS same_cohorts
),
day_numbers AS (
 SELECT 0 AS day_no
 UNION ALL SELECT day_no+1 FROM day_numbers JOIN args ON day_no<max_day
),
members AS (
 SELECT member_id, registered_utc,
        DATE(registered_utc + INTERVAL 8 HOUR) AS cohort_day
 FROM registrations JOIN args
 WHERE registered_utc >= TIMESTAMP(reg_start) - INTERVAL 8 HOUR
   AND registered_utc < TIMESTAMP(reg_end) - INTERVAL 8 HOUR
),
cohorts AS (SELECT cohort_day, COUNT(*) AS registered FROM members GROUP BY cohort_day),
complete_dates AS (
 SELECT coverage.business_day
 FROM coverage
 WHERE coverage.stream IN ('mall','draw')
 GROUP BY coverage.business_day HAVING COUNT(*) = 2
),
window_base AS (
 SELECT c.*, d.day_no, c.cohort_day+INTERVAL d.day_no DAY AS observe_day
 FROM cohorts c CROSS JOIN day_numbers d
),
readiness AS (
 SELECT w.*,
        (SELECT COUNT(*) FROM complete_dates g
         WHERE g.business_day BETWEEN w.cohort_day AND w.observe_day
           AND g.business_day < args.today) = w.day_no+1 AS window_complete
 FROM window_base w CROSS JOIN args
),
paid_per_day AS (
 SELECT m.cohort_day, DATE(p.paid_utc+INTERVAL 8 HOUR) AS paid_day, SUM(p.cent) AS revenue
 FROM members m JOIN captured_purchase p
   ON p.member_id=m.member_id AND p.paid_utc>=m.registered_utc
 CROSS JOIN args a
 WHERE p.paid_utc<TIMESTAMP(m.cohort_day+INTERVAL (a.max_day+1) DAY)-INTERVAL 8 HOUR
 GROUP BY m.cohort_day, DATE(p.paid_utc+INTERVAL 8 HOUR)
),
cohort_rows AS (
 SELECT r.cohort_day,r.day_no,r.registered,r.window_complete,
        CASE WHEN r.window_complete THEN COALESCE(SUM(p.revenue),0) END AS cumulative_cent
 FROM readiness r
 LEFT JOIN paid_per_day p ON p.cohort_day=r.cohort_day
                         AND p.paid_day BETWEEN r.cohort_day AND r.observe_day
 GROUP BY r.cohort_day,r.day_no,r.registered,r.window_complete
),
eligible_through_max AS (
 SELECT r.cohort_day
 FROM cohort_rows r CROSS JOIN args a
 WHERE r.day_no=a.max_day AND r.window_complete
),
included AS (
 SELECT 'COHORT' AS scope, cohort_day, day_no, registered,
        IF(window_complete,registered,0) AS observed_registered, cumulative_cent
 FROM cohort_rows
 UNION ALL
 SELECT 'TOTAL', NULL, r.day_no, SUM(r.registered),
        SUM(IF(r.window_complete AND (NOT a.same_cohorts OR e.cohort_day IS NOT NULL),
               r.registered,0)),
        SUM(CASE WHEN NOT a.same_cohorts OR e.cohort_day IS NOT NULL THEN r.cumulative_cent END)
 FROM cohort_rows r CROSS JOIN args a
 LEFT JOIN eligible_through_max e ON e.cohort_day=r.cohort_day
 GROUP BY r.day_no
)
SELECT scope,cohort_day,day_no,registered,observed_registered,
       IF(day_no=0,cumulative_cent,NULL) AS first_day_total_cent,
       cumulative_cent,
       ROUND(CAST(cumulative_cent AS DECIMAL(30,8))/NULLIF(observed_registered,0),2) AS ltv_cent_per_reg
FROM included
ORDER BY scope,cohort_day,day_no
