-- This view is at one row per eligible shipment; keep its grain for this KPI.
SELECT count() AS shipments,
       countIf(has(codes, 'RETRY')) AS affected_shipments,
       countIf(empty(codes)) AS without_event
FROM shipment
