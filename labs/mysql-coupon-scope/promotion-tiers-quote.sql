WITH coupon_candidates AS (
    /* INSERT_FIXED_COUPON_QUERY */
), options AS (
    SELECT c.coupon_id, c.applied_cent AS coupon_cent
    FROM coupon_candidates c
    JOIN buyer_coupon b ON b.buyer_id = %s AND b.coupon_id = c.coupon_id
    WHERE b.used_cart_id IS NULL
    UNION ALL
    SELECT NULL, 0
), basket_total AS (
    SELECT SUM(CAST(unit_price_cent AS DECIMAL(30, 0)) * quantity) AS subtotal_cent
    FROM checkout_line
    WHERE buyer_id = %s AND cart_id = %s AND selected = 1
), current_rule AS (
    SELECT r.promotion_id,r.revision,r.basis
    FROM promotion_active a JOIN promotion_revision r USING (promotion_id,revision)
    WHERE a.promotion_id = %s
), priced AS (
    SELECT o.*, b.subtotal_cent, r.promotion_id, r.revision,
           CASE r.basis WHEN 'BEFORE_COUPON' THEN b.subtotal_cent
                        WHEN 'AFTER_COUPON' THEN b.subtotal_cent - o.coupon_cent
           END AS threshold_basis_cent
    FROM options o CROSS JOIN basket_total b CROSS JOIN current_rule r
    WHERE b.subtotal_cent > 0
), ranked AS (
    SELECT p.*,t.threshold_cent,
           LEAST(COALESCE(t.amount_cent,0), subtotal_cent - coupon_cent) AS promo_cent,
           ROW_NUMBER() OVER (PARTITION BY p.coupon_id ORDER BY t.threshold_cent DESC) AS tier_pick
    FROM priced p
    LEFT JOIN promotion_tier t ON t.promotion_id=p.promotion_id AND t.revision=p.revision
                             AND t.threshold_cent<=p.threshold_basis_cent
)
SELECT coupon_id,revision,threshold_cent,promo_cent,
       subtotal_cent - coupon_cent - promo_cent AS pay_cent
FROM ranked
WHERE tier_pick=1
ORDER BY pay_cent,coupon_id IS NOT NULL,coupon_id;
