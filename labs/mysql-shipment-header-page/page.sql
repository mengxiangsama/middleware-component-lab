WITH eligible AS (
  SELECT h.id, h.created_at, h.fee_cent
  FROM shipment h
  WHERE (%(tracking)s IS NULL OR EXISTS (
    SELECT 1 FROM tracking m
    WHERE m.shipment_id = h.id AND m.tracking_no = %(tracking)s
  ))
),
page AS (
  SELECT id, created_at
  FROM eligible
  ORDER BY created_at DESC, id DESC
  LIMIT %(size)s OFFSET %(offset)s
),
totals AS (
  SELECT COUNT(*) AS shipment_count, COALESCE(SUM(fee_cent), 0) AS total_fee_cent
  FROM eligible
)
SELECT p.id AS shipment_id, t.id AS tracking_id, t.tracking_no,
       x.shipment_count, x.total_fee_cent
FROM totals x
LEFT JOIN page p ON TRUE
LEFT JOIN tracking t ON t.shipment_id = p.id
ORDER BY p.created_at DESC, p.id DESC, t.id ASC
