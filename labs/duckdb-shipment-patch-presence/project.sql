WITH updates AS (
    SELECT order_id,
           max(revision) AS order_rev,
           max(revision) FILTER (WHERE json_exists(payload, '$.tracking')) AS tracking_rev,
           arg_max_null(json_extract_string(payload, '$.tracking'), revision)
               FILTER (WHERE json_exists(payload, '$.tracking')) AS tracking,
           arg_max_null(json_extract_string(payload, '$.tracking'), revision) AS wrong_clear_on_missing,
           arg_max(json_extract_string(payload, '$.tracking'), revision) AS wrong_ignore_clear
    FROM patches GROUP BY order_id
)
SELECT o.order_id, order_rev, tracking_rev, tracking,
       CASE WHEN order_rev IS NULL THEN 'NO_HISTORY'
            WHEN tracking_rev IS NULL THEN 'NEVER_REPORTED'
            WHEN tracking IS NULL THEN 'CLEARED'
            ELSE 'CURRENT' END state,
       wrong_clear_on_missing, wrong_ignore_clear
FROM orders o LEFT JOIN updates u USING (order_id)
ORDER BY o.order_id
