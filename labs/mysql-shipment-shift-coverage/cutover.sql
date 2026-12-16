SELECT p.warehouse, p.revision, p.shift_start,
       CASE
           WHEN r.shift_start IS NOT NULL THEN 'REPORTED'
           WHEN p.due_at <= %(checked_at)s THEN 'OVERDUE_NO_RECEIPT'
           ELSE 'PENDING'
       END AS coverage,
       r.unmatched_count, p.due_at
FROM epoch_shift AS p
JOIN schedule_epoch AS e USING (warehouse, revision)
LEFT JOIN epoch_receipt AS r USING (warehouse, revision, shift_start)
WHERE p.shift_start >= %(window_start)s
  AND p.shift_start < %(window_end)s
  AND p.shift_start >= e.from_at
  AND NOT EXISTS (
      SELECT 1 FROM schedule_epoch AS next_epoch
      WHERE next_epoch.warehouse=p.warehouse
        AND next_epoch.from_at > e.from_at
        AND next_epoch.from_at <= p.shift_start
  )
ORDER BY p.warehouse, p.shift_start
