SELECT a.parcel_id, SUM(a.qty) AS allocated_units, SUM(a.qty * l.unit_cent) AS gross_line_cent
FROM parcel_line a
JOIN mall_parcel p USING (tenant_id, order_id, parcel_id)
JOIN mall_line l USING (tenant_id, order_id, line_id)
WHERE a.tenant_id=%s AND a.order_id=%s AND p.phase<>'CANCELLED'
GROUP BY a.parcel_id
ORDER BY a.parcel_id;
