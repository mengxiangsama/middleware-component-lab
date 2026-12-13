WITH price_view AS (
  SELECT b.box_id, b.status_order,
         COALESCE(b.promo_price, b.base_price) AS public_price,
         q.eligible_price
  FROM box_catalog b
  LEFT JOIN visitor_quote q ON q.box_id = b.box_id AND q.viewer_id = %s
  WHERE b.visible = 1
), rated AS (
  SELECT box_id, status_order,
         LEAST(public_price, COALESCE(eligible_price, public_price)) AS effective_price,
         CASE WHEN eligible_price < public_price THEN 'MEMBER_COUPON' ELSE 'PUBLIC' END AS source
  FROM price_view
)
SELECT box_id, status_order, effective_price, source
FROM rated
WHERE %s IS NULL
   OR status_order > %s
   OR (status_order = %s AND effective_price > %s)
   OR (status_order = %s AND effective_price = %s AND box_id > %s)
ORDER BY status_order, effective_price, box_id
LIMIT %s
