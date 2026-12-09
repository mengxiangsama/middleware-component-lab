-- Read-only preview. Bind authenticated buyer and the requested cart.
WITH cart AS (
    SELECT buyer_id, cart_id, revision AS cart_revision
    FROM checkout_cart WHERE buyer_id = %s AND cart_id = %s
), basket AS (
    SELECT l.spu_id, CAST(l.unit_price_cent AS DECIMAL(30, 0)) * l.quantity AS line_cent
    FROM cart c JOIN checkout_line l USING (buyer_id, cart_id)
    WHERE l.selected = 1
), candidates AS (
    SELECT c.cart_revision, p.coupon_id, p.scope_mode, p.revision AS policy_revision,
           p.threshold_cent, p.discount_cent,
           EXISTS (SELECT 1 FROM coupon_spu s WHERE s.coupon_id = p.coupon_id) AS configured_spus
    FROM cart c
    JOIN buyer_coupon g ON g.buyer_id = c.buyer_id AND g.used_cart_id IS NULL
    JOIN coupon_policy p ON p.coupon_id = g.coupon_id
), totals AS (
    SELECT c.*,
           COUNT(b.spu_id) AS matching_lines,
           COALESCE(SUM(b.line_cent), 0) AS eligible_cent
    FROM candidates c LEFT JOIN basket b ON
        c.scope_mode = 'ALL' OR EXISTS (
            SELECT 1 FROM coupon_spu s
            WHERE s.coupon_id = c.coupon_id AND s.spu_id = b.spu_id
        )
    GROUP BY c.cart_revision, c.coupon_id, c.scope_mode, c.policy_revision,
             c.threshold_cent, c.discount_cent, c.configured_spus
), classified AS (
    SELECT t.*,
           CASE
               WHEN scope_mode = 'SPU' AND NOT configured_spus THEN 'SCOPE_NOT_CONFIGURED'
               WHEN NOT EXISTS (SELECT 1 FROM basket) THEN 'NO_SELECTED_LINES'
               WHEN matching_lines = 0 THEN 'NO_MATCHING_ITEM'
               WHEN eligible_cent = 0 THEN 'NO_POSITIVE_AMOUNT'
               WHEN eligible_cent < threshold_cent THEN 'BELOW_THRESHOLD'
               ELSE 'AVAILABLE'
           END AS reason
    FROM totals t
)
SELECT coupon_id, cart_revision, policy_revision, scope_mode, matching_lines,
       eligible_cent, reason,
       CASE WHEN reason = 'BELOW_THRESHOLD' THEN threshold_cent - eligible_cent
            WHEN reason = 'AVAILABLE' THEN 0 END AS shortfall_cent,
       CASE WHEN reason = 'AVAILABLE' THEN LEAST(discount_cent, eligible_cent) ELSE 0 END AS applied_cent
FROM classified
ORDER BY coupon_id;
