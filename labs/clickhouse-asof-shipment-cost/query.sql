SELECT
    shipment.shipment_id,
    shipment.supplier_id,
    shipment.sku,
    shipment.shipped_at,
    shipment.quantity,
    if(cost.price_found = 1, cost.effective_at, NULL) AS cost_effective_at,
    if(cost.price_found = 1, cost.unit_cost, NULL) AS unit_cost,
    if(cost.price_found = 1, cost.unit_cost * shipment.quantity, NULL) AS shipment_cost
FROM shipments AS shipment
ASOF LEFT JOIN (
    SELECT supplier_id, sku, effective_at, unit_cost, toUInt8(1) AS price_found
    FROM supplier_cost_history
) AS cost
ON shipment.supplier_id = cost.supplier_id
AND shipment.sku = cost.sku
AND shipment.shipped_at >= cost.effective_at
ORDER BY shipment.shipment_id
SETTINGS join_algorithm = 'hash', join_use_nulls = 0;
