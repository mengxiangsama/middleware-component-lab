-- Inputs: edition, inclusive signup start, exclusive end, current business date, N.
WITH params AS (
    SELECT ?::INTEGER AS edition, ?::DATE AS lo, ?::DATE AS hi,
           ?::DATE AS today, ?::INTEGER AS n
),
targets AS (
    SELECT signup_day, signup_day + n AS target_day, member_id, today
    FROM signup CROSS JOIN params
    WHERE signup_day >= lo AND signup_day < hi
),
-- Build the expectation independently of which files arrived, once per target day.
required AS (
    SELECT d.target_day, s.origin
    FROM (SELECT DISTINCT target_day FROM targets) d
    JOIN source_span s ON d.target_day >= s.active_from AND d.target_day < s.inactive_from
),
available AS (
    SELECT r.edition, r.visit_day, r.origin
    FROM scheduled_receipt r JOIN params USING (edition)
    WHERE r.received_on <= today
),
coverage AS (
    SELECT q.target_day,
           string_agg(q.origin, '_' ORDER BY q.origin) AS planned,
           string_agg(q.origin, '_' ORDER BY q.origin)
               FILTER (WHERE a.origin IS NULL) AS missing
    FROM required q LEFT JOIN available a
      ON a.visit_day = q.target_day AND a.origin = q.origin
    GROUP BY q.target_day
),
tagged AS (
    SELECT t.signup_day, t.target_day, t.member_id,
           CASE WHEN t.target_day >= t.today THEN 'NOT_DUE'
                WHEN c.target_day IS NULL THEN 'NO_PLAN'
                WHEN c.missing IS NULL THEN 'READY'
                WHEN c.planned = 'app_web' AND c.missing = 'app_web' THEN 'MISSING_BOTH'
                ELSE 'MISSING_' || upper(c.missing) END AS status
    FROM targets t LEFT JOIN coverage c USING (target_day)
),
audience AS (
    SELECT DISTINCT visit_day, member_id
    FROM visits JOIN available USING (edition, visit_day, origin)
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
