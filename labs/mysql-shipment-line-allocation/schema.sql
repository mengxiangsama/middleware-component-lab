CREATE TABLE mall_order (
    tenant_id BIGINT UNSIGNED NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant_id, order_id)
) ENGINE=InnoDB;

CREATE TABLE mall_line (
    tenant_id BIGINT UNSIGNED NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    line_id BIGINT UNSIGNED NOT NULL,
    sku_id BIGINT UNSIGNED NOT NULL,
    unit_cent INT UNSIGNED NOT NULL,
    units INT UNSIGNED NOT NULL,
    allocated INT UNSIGNED NOT NULL DEFAULT 0,
    PRIMARY KEY (tenant_id, order_id, line_id),
    FOREIGN KEY (tenant_id, order_id) REFERENCES mall_order(tenant_id, order_id),
    CHECK (units > 0 AND allocated <= units)
) ENGINE=InnoDB;

CREATE TABLE mall_parcel (
    tenant_id BIGINT UNSIGNED NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    parcel_id BIGINT UNSIGNED NOT NULL,
    request_id VARBINARY(64),
    phase ENUM('PRE_HANDOFF','HANDOFF_PENDING','WAYBILL_CREATED','CANCELLED') NOT NULL DEFAULT 'PRE_HANDOFF',
    PRIMARY KEY (tenant_id, order_id, parcel_id),
    UNIQUE KEY request_scope (tenant_id, request_id),
    FOREIGN KEY (tenant_id, order_id) REFERENCES mall_order(tenant_id, order_id)
) ENGINE=InnoDB;

CREATE TABLE parcel_line (
    tenant_id BIGINT UNSIGNED NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    parcel_id BIGINT UNSIGNED NOT NULL,
    line_id BIGINT UNSIGNED NOT NULL,
    qty INT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant_id, order_id, parcel_id, line_id),
    FOREIGN KEY (tenant_id, order_id, parcel_id)
        REFERENCES mall_parcel (tenant_id, order_id, parcel_id),
    FOREIGN KEY (tenant_id, order_id, line_id)
        REFERENCES mall_line (tenant_id, order_id, line_id),
    CHECK (qty > 0)
) ENGINE=InnoDB;

CREATE TABLE handoff_intent (
    tenant_id BIGINT UNSIGNED NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    parcel_id BIGINT UNSIGNED NOT NULL,
    carrier_ref VARBINARY(64) NOT NULL UNIQUE,
    expected_qty BIGINT UNSIGNED NOT NULL,
    waybill VARBINARY(64),
    PRIMARY KEY (tenant_id,order_id,parcel_id),
    FOREIGN KEY (tenant_id,order_id,parcel_id)
        REFERENCES mall_parcel (tenant_id,order_id,parcel_id),
    CHECK (expected_qty > 0)
) ENGINE=InnoDB;
