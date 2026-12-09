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
), promo_rule AS (
    SELECT %s AS basis, %s AS threshold_cent, %s AS amount_cent
), priced AS (
    SELECT o.coupon_id, b.subtotal_cent, o.coupon_cent,
           CASE p.basis WHEN 'BEFORE_COUPON' THEN b.subtotal_cent
                        WHEN 'AFTER_COUPON' THEN b.subtotal_cent - o.coupon_cent
           END AS threshold_basis_cent,
           p.threshold_cent, p.amount_cent
    FROM options o
    CROSS JOIN basket_total b
    CROSS JOIN promo_rule p
    WHERE b.subtotal_cent > 0
      AND p.basis IN ('BEFORE_COUPON', 'AFTER_COUPON')
      AND p.threshold_cent >= 0 AND p.amount_cent > 0
), stacked AS (
    SELECT coupon_id, subtotal_cent, coupon_cent, threshold_basis_cent,
           CASE WHEN threshold_basis_cent >= threshold_cent
                THEN LEAST(amount_cent, subtotal_cent - coupon_cent)
                ELSE 0 END AS promo_cent
    FROM priced
)
SELECT coupon_id, subtotal_cent, coupon_cent, threshold_basis_cent, promo_cent,
       subtotal_cent - coupon_cent - promo_cent AS pay_cent
FROM stacked
ORDER BY pay_cent, coupon_id IS NOT NULL, coupon_id;
