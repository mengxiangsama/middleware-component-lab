CREATE TABLE shipments (
    shipment_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    source_no VARCHAR(32) NOT NULL UNIQUE,
    freight_cents INT NOT NULL,
    operator_note VARCHAR(32) NOT NULL DEFAULT 'UNREVIEWED'
) ENGINE=InnoDB;

CREATE TABLE shipment_receipts (
    shipment_id BIGINT NOT NULL PRIMARY KEY,
    receipt_no VARCHAR(40) NOT NULL,
    FOREIGN KEY (shipment_id) REFERENCES shipments (shipment_id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE shipment_audit (
    event_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    source_no VARCHAR(32) NOT NULL,
    shipment_id BIGINT NOT NULL,
    action_name VARCHAR(6) NOT NULL
) ENGINE=InnoDB;

CREATE TRIGGER shipments_insert AFTER INSERT ON shipments FOR EACH ROW
INSERT INTO shipment_audit (source_no, shipment_id, action_name)
VALUES (NEW.source_no, NEW.shipment_id, 'INSERT');

CREATE TRIGGER shipments_update AFTER UPDATE ON shipments FOR EACH ROW
INSERT INTO shipment_audit (source_no, shipment_id, action_name)
VALUES (NEW.source_no, NEW.shipment_id, 'UPDATE');

CREATE TRIGGER shipments_delete AFTER DELETE ON shipments FOR EACH ROW
INSERT INTO shipment_audit (source_no, shipment_id, action_name)
VALUES (OLD.source_no, OLD.shipment_id, 'DELETE');

INSERT INTO shipments (source_no, freight_cents, operator_note)
VALUES ('replace-101', 1000, 'REVIEWED'), ('upsert-101', 1000, 'REVIEWED');

INSERT INTO shipment_receipts (shipment_id, receipt_no)
SELECT shipment_id, CONCAT('receipt-', source_no) FROM shipments;
