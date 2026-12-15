-- Apply once after batch.sql and resume.sql. Keep cancelled batch IDs reserved.
BEGIN IMMEDIATE;
CREATE TABLE cancelled_shipment_upload (
    supplier TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    plan_digest TEXT NOT NULL CHECK (length(plan_digest) = 64),
    progress_version TEXT NOT NULL CHECK (length(progress_version) = 64),
    removed_parts INTEGER NOT NULL CHECK (removed_parts > 0),
    PRIMARY KEY (supplier, batch_id)
) WITHOUT ROWID;

-- Older clients also write to these tables. Protect both entry points.
CREATE TRIGGER block_cancelled_batch BEFORE INSERT ON shipment_batch
WHEN EXISTS (SELECT 1 FROM cancelled_shipment_upload
             WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'shipment upload: cancelled');
END;

CREATE TRIGGER block_cancelled_part BEFORE INSERT ON pending_shipment_part
WHEN EXISTS (SELECT 1 FROM cancelled_shipment_upload
             WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'shipment upload: cancelled');
END;
COMMIT;
