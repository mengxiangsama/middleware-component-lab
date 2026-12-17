-- Dedicated batch.sql database. One immutable file per server-assigned batch.
BEGIN IMMEDIATE;

CREATE TABLE shipment_file (
    supplier TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    upload_id TEXT NOT NULL,
    plan_digest TEXT NOT NULL,
    accepted INTEGER NOT NULL CHECK (accepted > 0),
    committed INTEGER NOT NULL CHECK (committed IN (0, 1)),
    PRIMARY KEY (supplier, batch_id)
) WITHOUT ROWID;

CREATE TABLE shipment_block (
    supplier TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    start_byte INTEGER NOT NULL CHECK (start_byte >= 0),
    payload BLOB NOT NULL CHECK (length(payload) > 0),
    PRIMARY KEY (supplier, batch_id, start_byte),
    FOREIGN KEY (supplier, batch_id) REFERENCES shipment_file (supplier, batch_id)
) WITHOUT ROWID;

-- The byte consumer marks the verified file in the same transaction as the receipt.
CREATE TRIGGER require_completed_file BEFORE INSERT ON shipment_batch
WHEN NOT EXISTS (SELECT 1 FROM shipment_file WHERE supplier=NEW.supplier
                 AND batch_id=NEW.batch_id AND plan_digest=NEW.digest AND committed=1)
BEGIN
    SELECT RAISE(ABORT, 'shipment_batch: incomplete upload');
END;

COMMIT;
