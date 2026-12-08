CREATE TABLE shipment (
    shipment_id BIGINT PRIMARY KEY,
    state ENUM('PACKED','DISPATCHED') NOT NULL,
    packages INT UNSIGNED NOT NULL CHECK (packages > 0),
    units_per_package INT UNSIGNED NOT NULL CHECK (units_per_package > 0)
) ENGINE=InnoDB;
CREATE TABLE shipment_outbox (
    event_id VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    shipment_id BIGINT NOT NULL,
    payload JSON NOT NULL,
    sent BOOLEAN NOT NULL DEFAULT FALSE,
    lease_until BIGINT NOT NULL DEFAULT 0,
    owner VARCHAR(40) NULL,
    generation BIGINT UNSIGNED NOT NULL DEFAULT 0,
    KEY ready_outbox(sent, lease_until, event_id),
    FOREIGN KEY (shipment_id) REFERENCES shipment(shipment_id)
) ENGINE=InnoDB;
