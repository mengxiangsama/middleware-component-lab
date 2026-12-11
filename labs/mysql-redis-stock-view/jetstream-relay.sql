CREATE TABLE sku_stock_published (
    sku_id BIGINT UNSIGNED NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (sku_id, revision),
    FOREIGN KEY (sku_id, revision) REFERENCES sku_stock_outbox(sku_id, revision)
) ENGINE=InnoDB;
