WITH planned AS (
  SELECT p.warehouse, p.shift_start,
         MAX(CASE WHEN p.due_at <= %(checked_at)s THEN p.shift_start END)
           OVER (PARTITION BY p.warehouse) AS latest_due,
         (p.due_at <= %(checked_at)s AND r.shift_start IS NULL) AS missing
  FROM shift_plan p
  LEFT JOIN shift_receipt r ON r.warehouse=p.warehouse AND r.shift_start=p.shift_start
                           AND r.input_revision=p.input_revision
  WHERE p.shift_start >= %(window_start)s AND p.shift_start < %(window_end)s
), runs AS (
  SELECT warehouse, shift_start, latest_due, missing,
         SUM(1-missing) OVER (PARTITION BY warehouse ORDER BY shift_start ROWS UNBOUNDED PRECEDING)
           AS run_group
  FROM planned
  WHERE shift_start <= latest_due
), grouped AS (
  SELECT warehouse, run_group, SUM(missing) AS missing_count,
         MAX(shift_start=latest_due) AS ends_at_latest_due
  FROM runs
  GROUP BY warehouse, run_group
)
SELECT warehouse, SUM(missing_count) AS total_missing, MAX(missing_count) AS longest_run,
       MAX(CASE WHEN ends_at_latest_due THEN missing_count ELSE 0 END) AS current_run
FROM grouped
GROUP BY warehouse
ORDER BY warehouse
