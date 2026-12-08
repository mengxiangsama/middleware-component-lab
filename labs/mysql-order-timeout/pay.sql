UPDATE shop_order
SET status = 'PAID'
WHERE id = %s AND status = 'PENDING' AND %s < expires_at;
