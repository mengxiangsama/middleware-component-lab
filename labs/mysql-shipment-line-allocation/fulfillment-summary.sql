-- Collapse shipments and cancellations at immutable original-line grain first.
WITH scoped AS (
    SELECT tenant_id, order_id, line_id, units
    FROM mall_line WHERE tenant_id = %(tenant)s AND order_id = %(order)s
), handoffs AS (
    SELECT p.tenant_id, p.order_id, p.line_id, SUM(p.qty) AS shipped,
           MIN(h.occurred_at) AS first_part, MAX(h.occurred_at) AS last_part
    FROM scoped AS l JOIN parcel_line AS p USING (tenant_id, order_id, line_id)
    JOIN physical_handoff AS h USING (tenant_id, order_id, parcel_id)
    GROUP BY p.tenant_id, p.order_id, p.line_id
), per_line AS (
    SELECT l.units, COALESCE(h.shipped, 0) AS shipped,
           COALESCE(c.canceled_qty, 0) AS canceled, h.first_part, h.last_part
    FROM scoped AS l LEFT JOIN handoffs AS h USING (tenant_id, order_id, line_id)
    LEFT JOIN final_line_cancel AS c USING (tenant_id, order_id, line_id)
), totals AS (
    SELECT COUNT(*) AS line_count, SUM(units) AS ordered, SUM(shipped) AS shipped,
           SUM(canceled) AS canceled, SUM(shipped+canceled > units) AS bad_lines,
           MIN(first_part) AS first_part, MAX(last_part) AS last_part
    FROM per_line
)
SELECT CASE
           WHEN bad_lines > 0 THEN 'REVIEW'
           WHEN shipped = ordered THEN 'FULL_SHIPPED'
           WHEN shipped + canceled = ordered THEN 'CLOSED_WITH_CANCELLATION'
           WHEN shipped > 0 THEN 'PARTIAL'
           ELSE 'PENDING'
       END AS fulfillment_state,
       ordered,
       IF(bad_lines=0, shipped, NULL) AS shipped,
       IF(bad_lines=0, canceled, NULL) AS canceled,
       IF(bad_lines=0, ordered-shipped-canceled, NULL) AS pending,
       IF(bad_lines=0, first_part, NULL) AS first_handoff_at,
       IF(bad_lines=0 AND shipped=ordered, last_part, NULL) AS all_shipped_at
FROM totals
WHERE line_count > 0
