SELECT p.warehouse, p.shift_start,
       CASE
           WHEN r.shift_start IS NOT NULL THEN 'REPORTED'
           WHEN p.due_at <= %(checked_at)s THEN 'OVERDUE_NO_RECEIPT'
           ELSE 'PENDING'
       END AS coverage,
       r.unmatched_count, p.due_at, p.input_revision
FROM shift_plan AS p
LEFT JOIN shift_receipt AS r
       ON r.warehouse = p.warehouse AND r.shift_start = p.shift_start
      AND r.input_revision = p.input_revision
WHERE p.shift_start >= %(window_start)s
  AND p.shift_start < %(window_end)s
ORDER BY p.warehouse, p.shift_start
