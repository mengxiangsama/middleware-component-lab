WITH wanted AS (
    SELECT j.axis_id, j.value_id
    FROM JSON_TABLE(%(selection)s, '$[*]' COLUMNS (
        axis_id DECIMAL(20,0) PATH '$[0]' ERROR ON EMPTY ERROR ON ERROR,
        value_id DECIMAL(20,0) PATH '$[1]' ERROR ON EMPTY ERROR ON ERROR
    )) AS j
), scoped_axes AS (
    SELECT axis_id FROM axis WHERE tenant=%(tenant)s AND product_id=%(product)s
), mapping AS (
    SELECT sku_id, axis_id, value_id FROM sku_value
    WHERE tenant=%(tenant)s AND product_id=%(product)s
), check_input AS (
    SELECT
      EXISTS (
        SELECT 1 FROM wanted AS w
        LEFT JOIN allowed_value AS a ON a.tenant=%(tenant)s AND a.product_id=%(product)s
          AND a.axis_id=w.axis_id AND a.value_id=w.value_id
        WHERE a.value_id IS NULL
      ) OR (SELECT COUNT(*) FROM wanted) <> (SELECT COUNT(DISTINCT axis_id) FROM wanted) AS invalid,
      EXISTS (
        SELECT 1 FROM scoped_axes AS a
        WHERE NOT EXISTS (SELECT 1 FROM wanted AS w WHERE w.axis_id=a.axis_id)
      ) AS incomplete
)
SELECT s.sku_id, s.stock
FROM sku AS s CROSS JOIN check_input AS i
WHERE s.tenant=%(tenant)s AND s.product_id=%(product)s AND s.listed=1
  AND i.invalid=0
  AND (%(exact)s=0 OR i.incomplete=0)
  AND NOT EXISTS (
      SELECT 1 FROM wanted AS w
      WHERE NOT EXISTS (
          SELECT 1 FROM mapping AS m
          WHERE m.sku_id=s.sku_id AND m.axis_id=w.axis_id AND m.value_id=w.value_id
      )
  )
  AND (%(exact)s=0 OR (SELECT COUNT(*) FROM mapping AS m WHERE m.sku_id=s.sku_id)
                    = (SELECT COUNT(*) FROM wanted))
ORDER BY s.sku_id
