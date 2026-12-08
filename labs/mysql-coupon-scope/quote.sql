WITH basket AS (
    SELECT spu_id, CAST(unit_price_cent AS DECIMAL(30, 0)) * quantity AS line_cent
    FROM checkout_line
    WHERE buyer_id = %s AND cart_id = %s AND selected = 1
), eligible AS (
    SELECT c.coupon_id, c.threshold_cent, c.discount_cent,
           SUM(b.line_cent) AS eligible_cent
    FROM buyer_coupon g
    JOIN coupon_policy c ON c.coupon_id = g.coupon_id AND g.buyer_id = %s
    CROSS JOIN basket b
    WHERE c.scope_mode = 'ALL'
       OR (c.scope_mode = 'SPU' AND EXISTS (
           SELECT 1
           FROM coupon_spu s
           WHERE s.coupon_id = c.coupon_id AND s.spu_id = b.spu_id
       ))
    GROUP BY c.coupon_id, c.threshold_cent, c.discount_cent
)
SELECT coupon_id, eligible_cent, LEAST(discount_cent, eligible_cent) AS applied_cent
FROM eligible
WHERE eligible_cent > 0 AND eligible_cent >= threshold_cent
ORDER BY applied_cent DESC, coupon_id ASC;
