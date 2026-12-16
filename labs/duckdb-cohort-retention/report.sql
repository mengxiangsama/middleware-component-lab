-- Inputs: edition, inclusive signup start, exclusive end, current business date, N.
WITH params AS (
    SELECT ?::INTEGER AS edition, ?::DATE AS lo, ?::DATE AS hi,
           ?::DATE AS today, ?::INTEGER AS n
),
coverage AS (
    SELECT visit_day, bool_or(origin = 'app') AS app, bool_or(origin = 'web') AS web
    FROM receipt JOIN params USING (edition)
    WHERE received_on <= today
    GROUP BY visit_day
),
targets AS (
    SELECT signup_day, signup_day + n AS target_day, member_id, today
    FROM signup CROSS JOIN params
    WHERE signup_day >= lo AND signup_day < hi
),
tagged AS (
    SELECT signup_day, target_day, member_id,
           CASE WHEN target_day >= today THEN 'NOT_DUE'
                WHEN c.visit_day IS NULL THEN 'MISSING_BOTH'
                WHEN NOT app THEN 'MISSING_APP'
                WHEN NOT web THEN 'MISSING_WEB'
                ELSE 'READY' END AS status
    FROM targets LEFT JOIN coverage c ON target_day = c.visit_day
),
-- Collapse duplicates across both sources before joining to the denominator.
audience AS (
    SELECT DISTINCT visit_day, member_id
    FROM visits JOIN params USING (edition)
),
cells AS (
    SELECT signup_day, target_day, status, count(*) AS cohort_size,
           CASE WHEN status = 'READY' THEN count(*) END AS observed_signups,
           CASE WHEN status = 'READY' THEN count(a.member_id) END AS retained
    FROM tagged t LEFT JOIN audience a
      ON t.target_day = a.visit_day AND t.member_id = a.member_id
    GROUP BY signup_day, target_day, status
),
combined AS (
    SELECT * FROM cells
    UNION ALL
    SELECT NULL, NULL, 'TOTAL', sum(cohort_size), sum(observed_signups), sum(retained)
    FROM cells HAVING count(*) > 0
)
SELECT signup_day, target_day, status, cohort_size, observed_signups, retained,
       round(100.0 * retained / nullif(observed_signups, 0), 2) AS pct
FROM combined ORDER BY signup_day NULLS LAST;
