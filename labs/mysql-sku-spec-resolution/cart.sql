-- One active, non-reserving cart per account in this fixture.
CREATE TABLE cart_owner (
    tenant BIGINT UNSIGNED, buyer BIGINT UNSIGNED,
    generation BIGINT UNSIGNED NOT NULL DEFAULT 1 CHECK (generation>0),
    PRIMARY KEY (tenant, buyer)
) ENGINE=InnoDB;

CREATE TABLE cart_line (
    tenant BIGINT UNSIGNED, buyer BIGINT UNSIGNED, product_id BIGINT UNSIGNED,
    revision BIGINT UNSIGNED, sku_id BIGINT UNSIGNED,
    selection VARBINARY(2048) NOT NULL,
    quantity INT UNSIGNED NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (tenant, buyer, product_id, revision, sku_id),
    FOREIGN KEY (tenant, buyer) REFERENCES cart_owner (tenant, buyer)
) ENGINE=InnoDB;

CREATE TABLE cart_add_receipt (
    tenant BIGINT UNSIGNED, buyer BIGINT UNSIGNED, request_id VARBINARY(64),
    payload VARBINARY(2048) NOT NULL,
    sku_id BIGINT UNSIGNED NOT NULL,
    quantity_after INT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant, buyer, request_id),
    FOREIGN KEY (tenant, buyer) REFERENCES cart_owner (tenant, buyer)
) ENGINE=InnoDB;

-- Same key and payload in the archive. MySQL LIKE does not copy foreign keys.
CREATE TABLE cart_add_receipt_archive LIKE cart_add_receipt;
ALTER TABLE cart_add_receipt_archive ADD FOREIGN KEY (tenant,buyer) REFERENCES cart_owner (tenant,buyer);
