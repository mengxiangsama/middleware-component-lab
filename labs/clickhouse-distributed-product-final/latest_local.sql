-- Run locally on each shard. Never discard the stock field on a tombstone.
-- The outer limit includes one overflow row, checked by projection_repair.py.
SELECT origin, sku_id, event_version, groupUniqArray(2)(tuple(stock, deleted)) AS payloads
FROM (
    SELECT 'source' AS origin, sku_id, event_version, stock, deleted
    FROM plain_local WHERE shop_id = {shop_id:UInt64}
    UNION ALL
    SELECT 'target' AS origin, sku_id, event_version, stock, deleted
    FROM product_local WHERE shop_id = {shop_id:UInt64}
)
GROUP BY origin, sku_id, event_version
ORDER BY origin, sku_id, event_version DESC
LIMIT 1 BY origin, sku_id
LIMIT {row_cap:UInt64}
SETTINGS read_overflow_mode = 'throw', group_by_overflow_mode = 'throw',
         sort_overflow_mode = 'throw', result_overflow_mode = 'throw'
