-- Only for orders that must have inventory reservations. Read-only review list.
SELECT o.id, COUNT(r.sku_id) AS reservation_count,
       COUNT(CASE WHEN r.released = FALSE THEN 1 END) AS unreleased
FROM shop_order AS o
LEFT JOIN reservation AS r ON r.order_id = o.id
WHERE o.status = 'CLOSED' AND o.id > %s
GROUP BY o.id
HAVING reservation_count = 0 OR unreleased > 0
ORDER BY o.id
LIMIT %s;
