WITH updates AS (
    SELECT order_id,
           max(revision) AS order_rev,
           -- Older tables may already contain ambiguous revisions. Never pick
           -- one value or silently skip that row and expose a previous label.
           bool_or(len(json_keys(payload)) <> list_unique(json_keys(payload))) AS duplicate_keys,
           max(revision) FILTER (WHERE json_exists(payload, '$.tracking')) AS tracking_rev,
           arg_max_null(json_extract_string(payload, '$.tracking'), revision)
               FILTER (WHERE json_exists(payload, '$.tracking')) AS tracking
    FROM patches GROUP BY order_id
)
SELECT o.order_id, order_rev,
       CASE WHEN NOT duplicate_keys THEN tracking_rev END AS tracking_rev,
       CASE WHEN NOT duplicate_keys THEN tracking END AS tracking,
       CASE WHEN order_rev IS NULL THEN 'NO_HISTORY'
            WHEN duplicate_keys THEN 'DUPLICATE_KEYS'
            WHEN u.tracking_rev IS NULL THEN 'NEVER_REPORTED'
            WHEN u.tracking IS NULL THEN 'CLEARED'
            ELSE 'CURRENT' END state
FROM orders o LEFT JOIN updates u USING (order_id)
ORDER BY o.order_id;
