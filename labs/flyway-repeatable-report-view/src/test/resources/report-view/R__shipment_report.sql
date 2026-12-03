CREATE OR REPLACE VIEW shipment_report AS
SELECT warehouse, SUM(units) AS reported_units
FROM shipment_order
GROUP BY warehouse;
