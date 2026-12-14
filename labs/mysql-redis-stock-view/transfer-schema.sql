CREATE TABLE sku_transfer_head (
    sku BIGINT UNSIGNED PRIMARY KEY,
    revision BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;

CREATE TABLE sku_balance (
    sku BIGINT UNSIGNED NOT NULL,
    warehouse ENUM('east','west') NOT NULL,
    units INT UNSIGNED NOT NULL,
    PRIMARY KEY (sku,warehouse),
    FOREIGN KEY (sku) REFERENCES sku_transfer_head(sku)
) ENGINE=InnoDB;

CREATE TABLE sku_transfer_receipt (
    sku BIGINT UNSIGNED NOT NULL,
    reference VARBINARY(32) NOT NULL,
    source_wh ENUM('east','west') NOT NULL,
    units INT UNSIGNED NOT NULL CHECK (units>0),
    revision BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (sku,reference),
    UNIQUE KEY transfer_revision (sku,revision),
    FOREIGN KEY (sku) REFERENCES sku_transfer_head(sku)
) ENGINE=InnoDB;

CREATE TABLE sku_snapshot_outbox (
    sku BIGINT UNSIGNED NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    east INT UNSIGNED NOT NULL,
    west INT UNSIGNED NOT NULL,
    PRIMARY KEY (sku,revision),
    FOREIGN KEY (sku) REFERENCES sku_transfer_head(sku)
) ENGINE=InnoDB;
