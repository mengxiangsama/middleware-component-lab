CREATE TABLE sku_stock (
    sku_id BIGINT NOT NULL PRIMARY KEY,
    available INT UNSIGNED NOT NULL,
    sellable BOOLEAN NOT NULL CHECK (sellable IN (0,1))
) ENGINE=InnoDB;

CREATE TABLE purchase_order (
    order_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    buyer_id BIGINT NOT NULL,
    request_key VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    payload_hash BINARY(32) NOT NULL,
    status ENUM('PENDING','PAID','CLOSED') NOT NULL DEFAULT 'PENDING',
    expires_at BIGINT NOT NULL,
    KEY due_order (status, expires_at, order_id),
    UNIQUE KEY checkout_key (buyer_id, request_key)
) ENGINE=InnoDB;

CREATE TABLE reservation (
    order_id BIGINT NOT NULL,
    sku_id BIGINT NOT NULL,
    units INT UNSIGNED NOT NULL CHECK (units > 0),
    released BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (order_id, sku_id),
    FOREIGN KEY (order_id) REFERENCES purchase_order(order_id),
    FOREIGN KEY (sku_id) REFERENCES sku_stock(sku_id)
) ENGINE=InnoDB;
