-- Gate totals and produce the diagnostic keys in one statement.
SELECT
    multiIf(count() = 0, 'NO_INPUT', conflicts > 0, 'CONFLICT', 'READY') AS state,
    count() AS keys_seen,
    countIf(latest.1 > 1) AS conflicts,
    countIf(latest.1 = 1 AND tupleElement(tupleElement(latest, 2), 2) = 0) AS confirmed_active,
    if(state = 'READY', sumIf(toUInt128(tupleElement(tupleElement(latest, 2), 1)), latest.1 = 1 AND tupleElement(tupleElement(latest, 2), 2) = 0), NULL) AS total_cents,
    arraySort(groupArrayIf(tuple(shop_id, shipment_no, latest_revision), latest.1 > 1)) AS conflict_keys
FROM shipment_amount_latest;
