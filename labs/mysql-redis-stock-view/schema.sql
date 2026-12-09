CREATE TABLE sku_stock_view (
    sku_id BIGINT UNSIGNED PRIMARY KEY,
    revision BIGINT UNSIGNED NOT NULL,
    listed BOOLEAN NOT NULL CHECK (listed IN (0,1)),
    available INT UNSIGNED NOT NULL
) ENGINE=InnoDB;

CREATE TABLE sku_stock_outbox (
    sku_id BIGINT UNSIGNED NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    listed BOOLEAN NOT NULL CHECK (listed IN (0,1)),
    available INT UNSIGNED NOT NULL,
    PRIMARY KEY (sku_id, revision),
    FOREIGN KEY (sku_id) REFERENCES sku_stock_view(sku_id)
) ENGINE=InnoDB;
