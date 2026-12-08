CREATE TABLE inbox (
    event_id VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    shipment_id BIGINT NOT NULL,
    quantity BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;
CREATE TABLE dispatched_units (
    shipment_id BIGINT PRIMARY KEY,
    quantity BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;
CREATE TABLE event_conflict (
    event_id VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    payload_sha CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    conflicting_quantity BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (event_id,payload_sha)
) ENGINE=InnoDB;
