-- Optional, once after expiry.sql. Freeze a sweep observation, not the system clock.
BEGIN IMMEDIATE;
ALTER TABLE shipment_expiry_deadline ADD COLUMN due_seen INTEGER NOT NULL DEFAULT 0
    CHECK (due_seen IN (0, 1));

-- Keep the original queue order and four-column interface used by the receipt guards.
-- The two branches are disjoint. A marked row stays visible after a clock rollback.
CREATE INDEX shipment_seen_queue ON shipment_expiry_deadline(expires_ms,supplier,batch_id)
    WHERE due_seen=1;
DROP VIEW shipment_expiry_due;
CREATE VIEW shipment_expiry_due AS
SELECT supplier, batch_id, plan_digest, expires_ms
FROM shipment_expiry_deadline WHERE due_seen=1
UNION ALL
SELECT supplier, batch_id, plan_digest, expires_ms
FROM shipment_expiry_deadline
WHERE due_seen=0 AND expires_ms <= (SELECT now_ms FROM shipment_expiry_time);
COMMIT;
