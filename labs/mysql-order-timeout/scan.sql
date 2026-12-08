SELECT id, expires_at
FROM shop_order
WHERE status = 'PENDING' AND expires_at <= %s
  AND (expires_at > %s OR (expires_at = %s AND id > %s))
ORDER BY expires_at, id
LIMIT %s;
