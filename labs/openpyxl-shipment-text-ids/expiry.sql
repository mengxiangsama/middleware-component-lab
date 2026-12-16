-- Optional migration after cancel.sql. One UTC millisecond clock for all writers.
BEGIN IMMEDIATE;
CREATE TABLE shipment_expiry_policy (
    supplier TEXT PRIMARY KEY,
    window_ms INTEGER NOT NULL CHECK(typeof(window_ms)='integer' AND window_ms>0)
) WITHOUT ROWID;

CREATE TABLE shipment_expiry_deadline (
    supplier TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    plan_digest TEXT NOT NULL,
    expires_ms INTEGER NOT NULL CHECK(typeof(expires_ms)='integer'),
    PRIMARY KEY (supplier, batch_id)
) WITHOUT ROWID;
CREATE INDEX shipment_expiry_queue ON shipment_expiry_deadline(expires_ms,supplier,batch_id);

-- Both calls to 'now' within a sqlite3_step use the same instant.
CREATE VIEW shipment_expiry_time AS
SELECT CAST(strftime('%s','now') AS INTEGER) * 1000
       + CAST(substr(strftime('%f','now'),4,3) AS INTEGER) AS now_ms;

CREATE VIEW shipment_expiry_due AS
SELECT * FROM shipment_expiry_deadline
WHERE expires_ms <= (SELECT now_ms FROM shipment_expiry_time);

-- Only the first accepted part starts the clock. Never date a legacy upload from its next part.
CREATE TRIGGER shipment_expiry_start AFTER INSERT ON pending_shipment_part
WHEN NOT EXISTS (SELECT 1 FROM pending_shipment_part
                 WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id AND part_id<>NEW.part_id)
BEGIN
    INSERT INTO shipment_expiry_deadline(supplier,batch_id,plan_digest,expires_ms)
    SELECT NEW.supplier, NEW.batch_id, NEW.plan_digest,
           (SELECT now_ms FROM shipment_expiry_time) + window_ms
    FROM shipment_expiry_policy WHERE supplier=NEW.supplier;
END;

-- Even an older writer must not admit a late part or register a late receipt.
CREATE TRIGGER shipment_expiry_part BEFORE INSERT ON pending_shipment_part
WHEN EXISTS (SELECT 1 FROM shipment_expiry_due WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'shipment upload: expired');
END;

CREATE TRIGGER shipment_expiry_receipt BEFORE INSERT ON shipment_batch
WHEN EXISTS (SELECT 1 FROM shipment_expiry_due WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'shipment upload: expired');
END;

CREATE TRIGGER shipment_expiry_done AFTER INSERT ON shipment_batch
BEGIN
    DELETE FROM shipment_expiry_deadline WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id;
END;

CREATE TRIGGER shipment_expiry_cancel AFTER INSERT ON cancelled_shipment_upload
BEGIN
    DELETE FROM shipment_expiry_deadline WHERE supplier=NEW.supplier AND batch_id=NEW.batch_id;
END;
COMMIT;
