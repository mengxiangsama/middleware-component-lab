WITH page AS (
    SELECT tenant, shipment_id
    FROM shipment_header
    WHERE tenant = %s AND shipment_id > %s
    ORDER BY shipment_id
    LIMIT %s
), detail AS (
    SELECT d.tenant, d.shipment_id,
           ROW_NUMBER() OVER (PARTITION BY d.tenant,d.shipment_id ORDER BY d.line_no) AS rn,
           JSON_ARRAYAGG(JSON_OBJECT('line',d.line_no,'sku',d.sku,
                                    'waybill',d.waybill,'cents',d.cents))
           OVER (PARTITION BY d.tenant,d.shipment_id ORDER BY d.line_no
                 ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS detail_json
    FROM page AS p
    JOIN shipment_line AS d
      ON d.tenant=p.tenant AND d.shipment_id=p.shipment_id
    WHERE d.state='ACTIVE'
)
SELECT p.shipment_id, COALESCE(d.detail_json,JSON_ARRAY())
FROM page AS p
LEFT JOIN detail AS d
  ON d.tenant=p.tenant AND d.shipment_id=p.shipment_id AND d.rn=1
ORDER BY p.shipment_id
