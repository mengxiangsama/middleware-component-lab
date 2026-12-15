CREATE TABLE physical_handoff (
    tenant_id BIGINT UNSIGNED NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    parcel_id BIGINT UNSIGNED NOT NULL,
    receipt_id VARBINARY(64) NOT NULL,
    occurred_at DATETIME(6) NOT NULL,
    PRIMARY KEY (tenant_id, order_id, parcel_id),
    UNIQUE KEY original_receipt (tenant_id, receipt_id),
    FOREIGN KEY (tenant_id, order_id, parcel_id)
        REFERENCES mall_parcel (tenant_id, order_id, parcel_id)
) ENGINE=InnoDB;

CREATE TABLE final_line_cancel (
    tenant_id BIGINT UNSIGNED NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    line_id BIGINT UNSIGNED NOT NULL,
    canceled_qty INT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant_id, order_id, line_id),
    FOREIGN KEY (tenant_id, order_id, line_id)
        REFERENCES mall_line (tenant_id, order_id, line_id),
    CHECK (canceled_qty > 0)
) ENGINE=InnoDB;
