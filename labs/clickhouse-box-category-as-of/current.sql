-- Metric: type 2 in today's catalog, NOT type at order creation.
SELECT sumIf(o.paid_cent, cat.present = 1 AND cat.display_type = 2) AS current_type_2
FROM category_orders AS o
LEFT ALL JOIN (
    SELECT shop_id, product_id, display_type, toUInt8(1) AS present
    FROM catalog_current FINAL
) AS cat ON o.shop_id = cat.shop_id AND o.product_id = cat.product_id
WHERE o.shop_id = {shop_id:String}
      AND o.created_ms >= {start_ms:UInt64} AND o.created_ms < {end_ms:UInt64}
SETTINGS join_use_nulls = 0
