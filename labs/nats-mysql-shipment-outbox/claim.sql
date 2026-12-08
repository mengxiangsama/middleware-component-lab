SELECT event_id, payload, generation
FROM shipment_outbox
WHERE sent = FALSE AND lease_until <= %s
ORDER BY lease_until, event_id
LIMIT 1 FOR UPDATE SKIP LOCKED;
