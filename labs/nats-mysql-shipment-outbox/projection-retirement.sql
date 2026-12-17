-- Apply after schema-writer.sql on an empty lab database.
CREATE TABLE dispatch_required_projection (
    event_id VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    projection VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    PRIMARY KEY(event_id, projection)
) ENGINE=InnoDB;
CREATE TABLE dispatch_projection_receipt (
    event_id VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    projection VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    shipment_id BIGINT NOT NULL,
    quantity INT UNSIGNED NOT NULL,
    PRIMARY KEY(event_id, projection)
) ENGINE=InnoDB;
CREATE TABLE dispatch_projection_units (
    projection VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    shipment_id BIGINT NOT NULL,
    quantity INT UNSIGNED NOT NULL,
    PRIMARY KEY(projection, shipment_id)
) ENGINE=InnoDB;
CREATE TABLE shipment_outbox_history (
    event_id VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    payload JSON NOT NULL
) ENGINE=InnoDB;
