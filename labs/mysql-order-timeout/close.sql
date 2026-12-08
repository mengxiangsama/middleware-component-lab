UPDATE shop_order
SET status = 'CLOSED'
WHERE id = %s AND status = 'PENDING' AND expires_at <= %s;
