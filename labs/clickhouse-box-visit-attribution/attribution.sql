WITH
    {from_ms:Int64} AS window_start,
    {to_ms:Int64} AS window_end,
    toInt64(1800000) AS lookback_ms,
    eligible_views AS (
        SELECT shop_id, box_id, buyer_id, view_ms,
               uniqExact(entry) AS entry_count, min(entry) AS one_entry,
               toUInt8(1) AS present
        FROM box_views
        WHERE buyer_id > 0 AND action = 'detail' AND entry != ''
          AND view_ms >= window_start - lookback_ms AND view_ms < window_end
        GROUP BY shop_id, box_id, buyer_id, view_ms
    ),
    classified AS (
        SELECT p.id AS order_id, p.cents AS paid_cents, v.view_ms AS matched_view_ms,
               multiIf(p.buyer_id = 0, 'identity_unknown',
                       v.present = 0, 'no_qualifying_view',
                       p.paid_ms = v.view_ms, 'same_millisecond',
                       p.paid_ms - v.view_ms > lookback_ms, 'out_of_window',
                       v.entry_count > 1, 'ambiguous_entry',
                       'attributed') AS result,
               v.one_entry AS candidate_entry
        FROM paid_boxes AS p
        ASOF LEFT JOIN eligible_views AS v
            ON p.shop_id = v.shop_id AND p.box_id = v.box_id
           AND p.buyer_id = v.buyer_id AND p.paid_ms >= v.view_ms
        WHERE p.paid_ms >= window_start AND p.paid_ms < window_end
    )
SELECT order_id, paid_cents, result,
       if(result = 'attributed', candidate_entry, NULL) AS credited_entry,
       if(result = 'attributed', matched_view_ms, NULL) AS credited_view_ms
FROM classified
ORDER BY order_id
SETTINGS join_algorithm = 'hash', join_use_nulls = 0
