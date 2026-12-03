CREATE OR REPLACE VIEW shipment_report AS
SELECT warehouse, SUM(units) AS reported_units
FROM shipment_order
WHERE status = 'DISPATCHED'
GROUP BY warehouse;
