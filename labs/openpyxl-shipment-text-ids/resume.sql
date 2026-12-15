-- Add to an existing batch.sql database before accepting the first part.
BEGIN IMMEDIATE;

CREATE TABLE pending_shipment_part (
    supplier TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    part_id TEXT NOT NULL,
    plan_digest TEXT NOT NULL CHECK(length(plan_digest) = 64),
    rows_json TEXT NOT NULL,
    PRIMARY KEY (supplier, batch_id, part_id)
) WITHOUT ROWID;

-- A pending batch cannot be bypassed by the original all-at-once writer.
-- The completing writer removes its parts in the same transaction as the final inserts.
CREATE TRIGGER block_pending_shipment BEFORE INSERT ON shipment_batch
WHEN EXISTS (SELECT 1 FROM pending_shipment_part
             WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'shipment_batch: incomplete upload');
END;

COMMIT;
