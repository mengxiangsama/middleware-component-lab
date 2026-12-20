UPDATE checkout_order
SET state='CLOSED'
WHERE tenant=%s AND order_id=%s AND state='PENDING'
  AND pay_deadline <= CAST(%s AS DATETIME(3))
