CREATE TABLE member_address (
  member_id BIGINT PRIMARY KEY,
  address_ref VARBINARY(32) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE shipment (
  shipment_id BIGINT PRIMARY KEY,
  member_id BIGINT NOT NULL,
  revision INT NOT NULL,
  state ENUM('QUEUED','HANDOFF','UNKNOWN') NOT NULL
) ENGINE=InnoDB;

CREATE TABLE shipment_destination (
  shipment_id BIGINT NOT NULL,
  revision INT NOT NULL,
  address_ref VARBINARY(32) NOT NULL,
  PRIMARY KEY (shipment_id,revision),
  FOREIGN KEY (shipment_id) REFERENCES shipment(shipment_id)
) ENGINE=InnoDB;

CREATE TABLE handoff_intent (
  shipment_id BIGINT PRIMARY KEY,
  operation_id VARBINARY(64) NOT NULL UNIQUE,
  revision INT NOT NULL,
  FOREIGN KEY (shipment_id,revision) REFERENCES shipment_destination(shipment_id,revision)
) ENGINE=InnoDB;
