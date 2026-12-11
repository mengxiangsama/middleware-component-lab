-- Input is one fact row per (shop_id, order_id); if your facts are lines,
-- include the unique line key instead.
WITH candidates AS (
    SELECT o.shop_id AS shop_id, o.order_id AS order_id, o.paid_cent AS paid_cent,
           h.present = 1 AND o.created_ms >= h.valid_from_ms
                         AND o.created_ms < h.valid_to_ms AS at_event,
           h.display_type AS candidate_type
    FROM category_orders AS o
    LEFT ALL JOIN (
        SELECT shop_id, product_id, valid_from_ms, valid_to_ms, display_type, toUInt8(1) AS present
        FROM catalog_history
        WHERE shop_id = {shop_id:String}
          AND valid_from_ms < {end_ms:UInt64} AND valid_to_ms > {start_ms:UInt64}
    ) AS h ON o.shop_id = h.shop_id AND o.product_id = h.product_id
    WHERE o.shop_id = {shop_id:String}
      AND o.created_ms >= {start_ms:UInt64} AND o.created_ms < {end_ms:UInt64}
), per_order AS (
    SELECT shop_id, order_id, paid_cent,
           countIf(at_event) AS match_count,
           maxIf(candidate_type, at_event) AS only_if_unique
    FROM candidates
    GROUP BY shop_id, order_id, paid_cent
)
SELECT shop_id, order_id, paid_cent, match_count,
       if(match_count = 1, only_if_unique, NULL) AS type_at_order,
       multiIf(match_count = 0, 'missing', match_count > 1, 'conflict',
               only_if_unique = 2, 'type_2', 'other') AS bucket
FROM per_order
SETTINGS join_use_nulls = 0
