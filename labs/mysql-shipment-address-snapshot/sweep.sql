SELECT shipment_id,revision
FROM shipment
WHERE state='QUEUED' AND shipment_id>%s
ORDER BY shipment_id
LIMIT %s;
