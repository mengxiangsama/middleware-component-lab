-- mode and view are validated enums before execution. Bounds are inclusive cents.
WITH priced AS (
  SELECT l.shipment_id, l.units,
         CASE %(mode)s WHEN 'booked' THEN l.booked_cent
                       WHEN 'current' THEN c.unit_cent END AS unit_cent
  FROM shipment_item l
  LEFT JOIN catalog_price c ON c.sku = l.sku
),
rollup AS (
  SELECT shipment_id, SUM(units) AS units,
         SUM(CASE WHEN unit_cent IS NULL THEN units ELSE 0 END) AS missing_units,
         CASE WHEN COUNT(unit_cent) = COUNT(*) THEN SUM(units * unit_cent) END AS value_cent
  FROM priced
  GROUP BY shipment_id
),
eligible AS (
  SELECT h.id, h.created_at, r.units, r.missing_units, r.value_cent
  FROM shipment h JOIN rollup r ON r.shipment_id = h.id
  WHERE (%(view)s = 'range' AND r.value_cent BETWEEN %(min)s AND %(max)s)
     OR (%(view)s = 'pending' AND r.missing_units > 0)
),
page AS (
  SELECT * FROM eligible
  ORDER BY created_at DESC, id DESC
  LIMIT %(size)s OFFSET %(offset)s
),
totals AS (
  SELECT COUNT(*) AS shipment_count FROM eligible
)
SELECT p.id, p.units, p.missing_units, p.value_cent, t.shipment_count
FROM totals t LEFT JOIN page p ON TRUE
ORDER BY p.created_at DESC, p.id DESC
