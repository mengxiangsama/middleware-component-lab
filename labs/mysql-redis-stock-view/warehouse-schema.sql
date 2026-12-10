CREATE TABLE stock_by_warehouse (
  sku BIGINT UNSIGNED NOT NULL, warehouse VARCHAR(10) NOT NULL,
  revision BIGINT UNSIGNED NOT NULL, units INT UNSIGNED NOT NULL,
  PRIMARY KEY(sku,warehouse)
) ENGINE=InnoDB;
CREATE TABLE warehouse_outbox (
  sku BIGINT UNSIGNED NOT NULL, warehouse VARCHAR(10) NOT NULL,
  revision BIGINT UNSIGNED NOT NULL, units INT UNSIGNED NOT NULL,
  PRIMARY KEY(sku,warehouse,revision),
  FOREIGN KEY(sku,warehouse) REFERENCES stock_by_warehouse(sku,warehouse)
) ENGINE=InnoDB;
