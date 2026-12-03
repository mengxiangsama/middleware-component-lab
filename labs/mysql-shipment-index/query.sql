SELECT id, shipped_at, freight_cents
FROM shipment_history
WHERE shop_id = 8
  AND shipped_at >= '2026-12-08 00:00:00'
  AND shipped_at < '2026-12-09 00:00:00'
ORDER BY shipped_at, id;
