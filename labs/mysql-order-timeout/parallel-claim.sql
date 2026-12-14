SELECT id
FROM shop_order FORCE INDEX (due_order)
WHERE status = 'PENDING' AND expires_at <= %s
ORDER BY expires_at, id
LIMIT 1
FOR UPDATE SKIP LOCKED;
