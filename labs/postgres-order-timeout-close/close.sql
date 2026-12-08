-- The scanner calls this for one order_id at a time. A close and inventory release share one transaction.
WITH closed AS (
    UPDATE orders
    SET status = 'CLOSED'
    WHERE id = %(order_id)s
      AND status = 'PENDING'
      AND expires_at <= %(as_of)s
    RETURNING sku, reserved_units
)
UPDATE inventory i
SET available = i.available + closed.reserved_units
FROM closed
WHERE i.sku = closed.sku
RETURNING i.available;
