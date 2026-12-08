-- IDs from the scan are candidates only. Recheck status and expiry in close.sql.
SELECT id
FROM orders
WHERE status = 'PENDING' AND expires_at <= %(as_of)s
ORDER BY expires_at, id
LIMIT 100;
