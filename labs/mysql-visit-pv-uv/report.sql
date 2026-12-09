-- Bind: local start date (included), local end date (excluded), one normalized page.
-- The app should bound the date span (90 days in this example).
WITH RECURSIVE args AS (
    SELECT CAST(%s AS DATE) AS first_day, CAST(%s AS DATE) AS until_day,
           CAST(%s AS BINARY) AS page_key
),
calendar AS (
    SELECT first_day AS report_day FROM args WHERE first_day < until_day
    UNION ALL
    SELECT DATE_ADD(c.report_day, INTERVAL 1 DAY)
    FROM calendar c CROSS JOIN args a
    WHERE DATE_ADD(c.report_day, INTERVAL 1 DAY) < a.until_day
),
visible AS (
    SELECT DATE(CONVERT_TZ(v.occurred_utc, '+00:00', '+08:00')) AS report_day, v.member_id
    FROM page_visit v CROSS JOIN args a
    WHERE v.page = a.page_key
      AND v.occurred_utc >= CONVERT_TZ(CAST(a.first_day AS DATETIME), '+08:00', '+00:00')
      AND v.occurred_utc < CONVERT_TZ(CAST(a.until_day AS DATETIME), '+08:00', '+00:00')
),
daily AS (
    SELECT report_day, COUNT(*) AS pv,
           COUNT(member_id) AS logged_pv,
           COUNT(*) - COUNT(member_id) AS guest_pv,
           COUNT(DISTINCT member_id) AS logged_uv
    FROM visible GROUP BY report_day
)
SELECT 'DAY' AS row_kind, c.report_day,
       COALESCE(d.pv,0) AS pv, COALESCE(d.logged_pv,0) AS logged_pv,
       COALESCE(d.guest_pv,0) AS guest_pv, COALESCE(d.logged_uv,0) AS logged_uv
FROM calendar c LEFT JOIN daily d USING (report_day)
UNION ALL
SELECT 'PERIOD', CAST(NULL AS DATE), COUNT(*), COUNT(member_id),
       COUNT(*) - COUNT(member_id), COUNT(DISTINCT member_id)
FROM visible
ORDER BY row_kind, report_day;
