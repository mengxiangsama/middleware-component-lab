CREATE TABLE shop_order (
    id BIGINT PRIMARY KEY,
    status ENUM('PENDING','PAID','CLOSED') NOT NULL,
    expires_at BIGINT NOT NULL,
    KEY due_order (status, expires_at, id)
) ENGINE=InnoDB;
CREATE TABLE sku_stock (
    sku_id BIGINT PRIMARY KEY,
    available INT UNSIGNED NOT NULL
) ENGINE=InnoDB;
CREATE TABLE reservation (
    order_id BIGINT NOT NULL,
    sku_id BIGINT NOT NULL,
    quantity INT UNSIGNED NOT NULL CHECK (quantity > 0),
    released BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (order_id, sku_id),
    FOREIGN KEY (order_id) REFERENCES shop_order(id),
    FOREIGN KEY (sku_id) REFERENCES sku_stock(sku_id)
) ENGINE=InnoDB;
