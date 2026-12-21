-- For retained event history use FROM products_history as in verify_shards.reconcile(history=True).
-- Read available versions from both shards, not their already-filtered live views.
-- Keep at most two distinct payloads per identity and version: only uniqueness matters.
WITH per_version AS (
    SELECT shop_id, sku_id, event_version,
           groupUniqArray(2)(tuple(stock, deleted)) AS payloads
    FROM products_stable
    WHERE shop_id = {shop_id:UInt64}
    GROUP BY shop_id, sku_id, event_version
), latest AS (
    SELECT shop_id, sku_id, max(event_version) AS chosen_version,
           argMax(payloads, event_version) AS chosen_payloads
    FROM per_version
    GROUP BY shop_id, sku_id
)
SELECT shop_id, sku_id, chosen_version,
       if(length(chosen_payloads) = 1 AND chosen_payloads[1].2 = 0,
          toNullable(chosen_payloads[1].1), NULL) AS live_stock,
       multiIf(length(chosen_payloads) != 1, 'CONFLICT',
               chosen_payloads[1].2 NOT IN (0, 1), 'INVALID',
               chosen_payloads[1].2 = 1, 'DELETED', 'LIVE') AS state
FROM latest
ORDER BY shop_id, sku_id
SETTINGS skip_unavailable_shards = 0, optimize_skip_unused_shards = 0,
         distributed_group_by_no_merge = 0,
         read_overflow_mode = 'throw', read_overflow_mode_leaf = 'throw',
         group_by_overflow_mode = 'throw', sort_overflow_mode = 'throw',
         result_overflow_mode = 'throw', timeout_overflow_mode = 'throw'
