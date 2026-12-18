CREATE TABLE approved_import_account (
    supplier VARBINARY(48) NOT NULL,
    carrier VARBINARY(32) NOT NULL,
    carrier_account VARBINARY(48) NOT NULL,
    PRIMARY KEY(supplier,carrier,carrier_account)
) ENGINE=InnoDB;
CREATE TABLE scoped_import (
    supplier VARBINARY(48) NOT NULL,
    batch_id VARBINARY(48) NOT NULL,
    carrier VARBINARY(32) NOT NULL,
    carrier_account VARBINARY(48) NOT NULL,
    fingerprint BINARY(32) NOT NULL,
    row_count INT NOT NULL,
    piece_count BIGINT NOT NULL,
    sealed BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY(supplier,batch_id)
) ENGINE=InnoDB;
CREATE TABLE waybill_owner (
    carrier VARBINARY(32) NOT NULL,
    carrier_account VARBINARY(48) NOT NULL,
    tracking VARBINARY(128) NOT NULL,
    supplier VARBINARY(48) NOT NULL,
    batch_id VARBINARY(48) NOT NULL,
    PRIMARY KEY(carrier,carrier_account,tracking),
    FOREIGN KEY(supplier,batch_id) REFERENCES scoped_import(supplier,batch_id)
) ENGINE=InnoDB;
CREATE TABLE scoped_import_line (
    supplier VARBINARY(48) NOT NULL,
    batch_id VARBINARY(48) NOT NULL,
    ordinal INT NOT NULL,
    tracking VARBINARY(128) NOT NULL,
    quantity BIGINT NOT NULL CHECK(quantity > 0),
    PRIMARY KEY(supplier,batch_id,ordinal),
    FOREIGN KEY(supplier,batch_id) REFERENCES scoped_import(supplier,batch_id)
) ENGINE=InnoDB;
