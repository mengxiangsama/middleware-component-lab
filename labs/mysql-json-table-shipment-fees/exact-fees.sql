WITH expanded AS (
    SELECT batch_id, JSON_TYPE(JSON_EXTRACT(payload, '$.fees')) AS fee_kind, j.pos,
           JSON_EXTRACT(payload, CONCAT('$.fees[', j.pos - 1, '].amount')) AS raw_amount
    FROM fee_batch
    LEFT JOIN JSON_TABLE(
        CASE WHEN JSON_TYPE(JSON_EXTRACT(payload, '$.fees')) = 'ARRAY'
             THEN JSON_EXTRACT(payload, '$.fees') ELSE JSON_ARRAY() END,
        '$[*]' COLUMNS (pos FOR ORDINALITY)
    ) AS j ON TRUE
), rendered AS (
    SELECT *, JSON_UNQUOTE(raw_amount) AS amount_text FROM expanded
), validated AS (
    SELECT batch_id, fee_kind, pos,
           CASE WHEN JSON_TYPE(raw_amount) IN ('INTEGER', 'DOUBLE', 'DECIMAL')
                  AND REGEXP_LIKE(amount_text, '^-?[0-9]{1,10}([.][0-9]{1,2})?$', 'c')
                  AND NOT REGEXP_LIKE(amount_text, '[^0-9.-]', 'c')
                THEN CAST(amount_text AS DECIMAL(12,2))
           END AS exact_amount
    FROM rendered
)
SELECT batch_id,
       CASE WHEN NOT (fee_kind <=> 'ARRAY') THEN 'BAD_ARRAY'
            WHEN COUNT(pos) <> COUNT(exact_amount) THEN 'BAD_FEE'
            ELSE 'READY' END AS state,
       COUNT(pos) AS items,
       COUNT(pos) - COUNT(exact_amount) AS invalid_items,
       CASE WHEN fee_kind = 'ARRAY' AND COUNT(pos) = COUNT(exact_amount)
            THEN COALESCE(SUM(exact_amount), 0) END AS total_amount
FROM validated
GROUP BY batch_id, fee_kind
ORDER BY batch_id
