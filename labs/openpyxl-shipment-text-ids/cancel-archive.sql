-- Optional upgrade. Install archive-aware readers before moving any records.
BEGIN IMMEDIATE;
CREATE TABLE archived_shipment_cancellation (
    supplier TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    plan_digest TEXT NOT NULL CHECK (length(plan_digest)=64),
    progress_version TEXT NOT NULL CHECK (length(progress_version)=64),
    removed_parts INTEGER NOT NULL CHECK (removed_parts>0),
    PRIMARY KEY(supplier,batch_id)
) WITHOUT ROWID;
CREATE VIEW shipment_cancel_all AS
    SELECT supplier,batch_id,plan_digest,progress_version,removed_parts FROM cancelled_shipment_upload
    UNION ALL
    SELECT supplier,batch_id,plan_digest,progress_version,removed_parts FROM archived_shipment_cancellation;

DROP TRIGGER block_cancelled_batch;
DROP TRIGGER block_cancelled_part;
CREATE TRIGGER block_cancelled_batch BEFORE INSERT ON shipment_batch
WHEN EXISTS (SELECT 1 FROM shipment_cancel_all WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'shipment upload: cancelled');
END;
CREATE TRIGGER block_cancelled_part BEFORE INSERT ON pending_shipment_part
WHEN EXISTS (SELECT 1 FROM shipment_cancel_all WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'shipment upload: cancelled');
END;
COMMIT;
