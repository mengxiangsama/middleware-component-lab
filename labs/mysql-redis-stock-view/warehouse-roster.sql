CREATE TABLE warehouse_view_version (
  sku BIGINT PRIMARY KEY, epoch BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;
CREATE TABLE warehouse_view_member (
  sku BIGINT NOT NULL, epoch BIGINT UNSIGNED NOT NULL, warehouse VARCHAR(24) NOT NULL,
  PRIMARY KEY(sku,epoch,warehouse)
) ENGINE=InnoDB;
CREATE TABLE warehouse_view_units (
  sku BIGINT NOT NULL, epoch BIGINT UNSIGNED NOT NULL, warehouse VARCHAR(24) NOT NULL,
  units INT UNSIGNED NOT NULL,
  PRIMARY KEY(sku,epoch,warehouse),
  FOREIGN KEY(sku,epoch,warehouse) REFERENCES warehouse_view_member(sku,epoch,warehouse)
) ENGINE=InnoDB;
