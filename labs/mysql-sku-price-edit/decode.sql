WITH patch AS (SELECT CAST(%s AS JSON) AS body)
SELECT JSON_CONTAINS_PATH(body, 'one', '$.price_cents'),
       JSON_TYPE(JSON_EXTRACT(body, '$.price_cents')),
       JSON_UNQUOTE(JSON_EXTRACT(body, '$.price_cents'))
FROM patch
