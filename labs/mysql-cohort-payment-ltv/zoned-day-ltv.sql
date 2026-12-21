-- One reporting zone, immutable calendar revision and cohort per call. UTC DATETIME(3).
WITH RECURSIVE
args AS (
  SELECT %(calendar)s AS calendar_id, %(zone)s AS zone_id,
         CAST(%(cohort)s AS DATE) AS cohort_day,
         CAST(%(as_of)s AS DATETIME(3)) AS utc_cutoff,
         %(max_day)s AS max_day
),
grid AS (
  SELECT a.cohort_day AS day, 0 AS day_no FROM args a
  UNION ALL
  SELECT DATE_ADD(g.day, INTERVAL 1 DAY), g.day_no + 1
  FROM grid g CROSS JOIN args a WHERE g.day_no < a.max_day
),
covered AS (
  SELECT c.day
  FROM zone_coverage c JOIN args a USING (calendar_id, zone_id)
  WHERE c.stream IN ('mall','draw')
  GROUP BY c.day HAVING COUNT(*)=2
),
boundaries AS (
  SELECT g.day_no, b.start_utc, b.end_utc, c.day IS NOT NULL AS closed,
         LAG(b.end_utc) OVER (ORDER BY g.day_no) AS previous_end
  FROM grid g CROSS JOIN args a
  LEFT JOIN day_bounds b ON b.calendar_id=a.calendar_id
                        AND b.zone_id=a.zone_id AND b.day=g.day
  LEFT JOIN covered c ON c.day=g.day
),
ready AS (
  SELECT b.*, SUM(CASE WHEN start_utc IS NOT NULL AND end_utc <= a.utc_cutoff AND closed
                             AND (day_no=0 OR previous_end=start_utc)
                        THEN 1 ELSE 0 END) OVER (ORDER BY day_no) AS valid_days
  FROM boundaries b CROSS JOIN args a
),
members AS (
  SELECT m.member_id, m.registered_utc
  FROM boundaries b JOIN registrations m
    ON b.day_no=0 AND m.registered_utc >= b.start_utc AND m.registered_utc < b.end_utc
),
member_total AS (SELECT COUNT(*) AS registered FROM members),
amounts AS (
  SELECT r.day_no, SUM(p.cent) AS cents
  FROM ready r CROSS JOIN members m JOIN captured_purchase p
       ON p.member_id=m.member_id AND p.paid_utc >= m.registered_utc AND p.paid_utc < r.end_utc
  WHERE r.valid_days=r.day_no+1
  GROUP BY r.day_no
)
SELECT r.day_no,
       IF(d0.start_utc IS NULL, NULL, m.registered) AS registered,
       IF(r.valid_days=r.day_no+1, 'READY', 'PENDING') AS state,
       IF(r.valid_days=r.day_no+1, COALESCE(v.cents,0), NULL) AS cumulative_cent,
       IF(r.valid_days=r.day_no+1,
          ROUND(CAST(COALESCE(v.cents,0) AS DECIMAL(30,8))/NULLIF(m.registered,0),2), NULL)
          AS ltv_cent_per_reg
FROM ready r JOIN boundaries d0 ON d0.day_no=0
CROSS JOIN member_total m
LEFT JOIN amounts v ON v.day_no=r.day_no ORDER BY r.day_no
