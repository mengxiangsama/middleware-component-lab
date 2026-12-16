WITH bases AS (
    SELECT l.line_id,l.gross,l.eligible,h.coupon,h.promo,
           IF(l.eligible,l.gross,0) AS eligible_gross,
           SUM(IF(l.eligible,l.gross,0)) OVER () AS eligible_total
    FROM quote_line l JOIN quote_header h ON h.id=l.order_id
    WHERE h.id=%s
), coupon_parts AS (
    SELECT *,
      COALESCE((eligible_gross*coupon) DIV NULLIF(eligible_total,0),0) AS floor_coupon,
      COALESCE(MOD(eligible_gross*coupon,NULLIF(eligible_total,0)),0) AS residue_coupon
    FROM bases
), after_coupon AS (
    SELECT line_id,gross,eligible,promo,
      floor_coupon + IF(ROW_NUMBER() OVER (ORDER BY residue_coupon DESC, line_id)
          <= coupon - SUM(floor_coupon) OVER (),1,0) AS coupon_share
    FROM coupon_parts
), promo_bases AS (
    SELECT *,gross-coupon_share AS post_coupon,
          SUM(gross-coupon_share) OVER () AS promo_total
    FROM after_coupon
), promo_parts AS (
    SELECT *,
      COALESCE((post_coupon*promo) DIV NULLIF(promo_total,0),0) AS floor_promo,
      COALESCE(MOD(post_coupon*promo,NULLIF(promo_total,0)),0) AS residue_promo
    FROM promo_bases
), final_shares AS (
    SELECT line_id,gross,eligible,coupon_share,
      floor_promo + IF(ROW_NUMBER() OVER (ORDER BY residue_promo DESC,line_id)
          <= promo - SUM(floor_promo) OVER (),1,0) AS promo_share
    FROM promo_parts
)
SELECT line_id,gross,eligible,coupon_share,promo_share,gross-coupon_share-promo_share AS paid
FROM final_shares ORDER BY line_id
