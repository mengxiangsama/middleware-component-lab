CREATE TABLE destination_wakeup (
    shipment_id BIGINT NOT NULL,
    revision INT NOT NULL,
    sent BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY(shipment_id, revision),
    KEY unsent(sent, shipment_id, revision),
    FOREIGN KEY(shipment_id, revision) REFERENCES shipment_destination(shipment_id, revision)
) ENGINE=InnoDB;
