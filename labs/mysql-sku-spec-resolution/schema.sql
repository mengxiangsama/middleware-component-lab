CREATE TABLE product (
    tenant BIGINT UNSIGNED, product_id BIGINT UNSIGNED, revision BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant, product_id)
) ENGINE=InnoDB;

CREATE TABLE axis (
    tenant BIGINT UNSIGNED, product_id BIGINT UNSIGNED, axis_id BIGINT UNSIGNED,
    PRIMARY KEY (tenant, product_id, axis_id),
    FOREIGN KEY (tenant, product_id) REFERENCES product(tenant, product_id)
) ENGINE=InnoDB;

CREATE TABLE allowed_value (
    tenant BIGINT UNSIGNED, product_id BIGINT UNSIGNED,
    axis_id BIGINT UNSIGNED, value_id BIGINT UNSIGNED,
    PRIMARY KEY (tenant, product_id, axis_id, value_id),
    FOREIGN KEY (tenant, product_id, axis_id) REFERENCES axis(tenant, product_id, axis_id)
) ENGINE=InnoDB;

CREATE TABLE sku (
    tenant BIGINT UNSIGNED, product_id BIGINT UNSIGNED, sku_id BIGINT UNSIGNED,
    listed BOOLEAN NOT NULL, stock INT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant, product_id, sku_id),
    FOREIGN KEY (tenant, product_id) REFERENCES product(tenant, product_id)
) ENGINE=InnoDB;

CREATE TABLE sku_value (
    tenant BIGINT UNSIGNED, product_id BIGINT UNSIGNED, sku_id BIGINT UNSIGNED,
    axis_id BIGINT UNSIGNED, value_id BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant, product_id, sku_id, axis_id),
    FOREIGN KEY (tenant, product_id, sku_id) REFERENCES sku(tenant, product_id, sku_id),
    FOREIGN KEY (tenant, product_id, axis_id, value_id)
        REFERENCES allowed_value(tenant, product_id, axis_id, value_id)
) ENGINE=InnoDB;
