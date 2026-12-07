WITH latest AS (
    SELECT order_id,
           max(revision) AS revision,
           arg_max(tracking_id, revision) AS value_ignoring_null,
           arg_max_null(tracking_id, revision) AS tracking_id
    FROM label_events
    GROUP BY order_id
)
SELECT o.order_id,
       l.revision,
       l.value_ignoring_null,
       l.tracking_id,
       CASE WHEN l.revision IS NULL THEN 'NO_HISTORY'
            WHEN l.tracking_id IS NULL THEN 'NO_CURRENT_LABEL'
            ELSE 'HAS_CURRENT_LABEL'
        END AS current_state
FROM expected_orders o
LEFT JOIN latest l ON l.order_id = o.order_id
ORDER BY o.order_id;
