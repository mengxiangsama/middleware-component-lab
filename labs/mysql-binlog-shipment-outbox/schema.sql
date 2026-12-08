CREATE TABLE shipment_line (
    shipment_id VARCHAR(24) NOT NULL,
    line_id VARCHAR(24) NOT NULL,
    units INT NOT NULL CHECK (units > 0),
    PRIMARY KEY (shipment_id, line_id)
) ENGINE=InnoDB;

CREATE TABLE shipment_outbox (
    event_id VARCHAR(40) PRIMARY KEY,
    shipment_id VARCHAR(24) NOT NULL,
    line_id VARCHAR(24) NOT NULL,
    units INT NOT NULL CHECK (units > 0),
    FOREIGN KEY (shipment_id, line_id) REFERENCES shipment_line(shipment_id, line_id)
) ENGINE=InnoDB;
