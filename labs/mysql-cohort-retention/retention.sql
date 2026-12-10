-- Parameters: inclusive signup start, exclusive signup end, current business day.
WITH params AS (
    SELECT CAST(%s AS DATE) AS cohort_start, CAST(%s AS DATE) AS cohort_end,
           CAST(%s AS DATE) AS current_day
),
horizons AS (
    SELECT 1 AS day_n UNION ALL SELECT 3 UNION ALL SELECT 7
    UNION ALL SELECT 14 UNION ALL SELECT 30
),
targets AS (
    SELECT s.member_id,s.signup_day,h.day_n,
           DATE_ADD(s.signup_day, INTERVAL h.day_n DAY) AS target_day,p.current_day
    FROM signup_fact s CROSS JOIN horizons h CROSS JOIN params p
    WHERE s.signup_day>=p.cohort_start AND s.signup_day<p.cohort_end
),
tagged AS (
    SELECT t.*,
           CASE WHEN c.activity_day IS NOT NULL AND t.target_day<t.current_day
                THEN 1 ELSE 0 END AS observed
    FROM targets t LEFT JOIN activity_complete c ON c.activity_day=t.target_day
),
cells AS (
    SELECT t.signup_day,t.target_day,t.day_n,t.observed,
           COUNT(DISTINCT t.member_id) AS cohort_size,
           CASE WHEN t.observed=1 THEN COUNT(DISTINCT v.member_id) ELSE NULL END AS retained_n
    FROM tagged t
    LEFT JOIN visit_fact v ON t.observed=1 AND v.member_id=t.member_id AND v.activity_day=t.target_day
    GROUP BY t.signup_day,t.target_day,t.day_n,t.observed
),
report_rows AS (
    SELECT 'COHORT' AS row_kind,signup_day,target_day,day_n,cohort_size,
           CASE WHEN observed=1 THEN cohort_size ELSE NULL END AS observed_signups,
           retained_n,observed AS observed_cohorts,1 AS selected_cohorts
    FROM cells
    UNION ALL
    SELECT 'TOTAL',NULL,NULL,day_n,SUM(cohort_size),
           SUM(CASE WHEN observed=1 THEN cohort_size END),SUM(retained_n),SUM(observed),COUNT(*)
    FROM cells
    GROUP BY day_n
)
SELECT row_kind,signup_day,target_day,day_n,cohort_size,observed_signups,retained_n,
       ROUND(100.00*retained_n/NULLIF(observed_signups,0),2) AS retention_pct,
       observed_cohorts,selected_cohorts
FROM report_rows
ORDER BY row_kind,signup_day,day_n;
