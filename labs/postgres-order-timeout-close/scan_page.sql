-- Freeze the cutoff, not the set of matching rows. Start a new sweep with both keys NULL.
SELECT expires_at, id
FROM orders
WHERE status = 'PENDING'
  AND expires_at <= %(as_of)s
  AND (%(after_time)s::timestamptz IS NULL
       OR (expires_at, id) > (%(after_time)s::timestamptz, %(after_id)s::text))
ORDER BY expires_at, id
LIMIT %(page_size)s;
