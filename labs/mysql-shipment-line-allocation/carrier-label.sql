CREATE TABLE carrier_label (
    tenant_id BIGINT UNSIGNED NOT NULL,
    provider VARBINARY(24) NOT NULL,
    carrier_account VARBINARY(32) NOT NULL,
    label VARBINARY(64) NOT NULL,
    group_label VARBINARY(64) NOT NULL,
    label_role ENUM('GROUP_ONLY','PHYSICAL') NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    parcel_id BIGINT UNSIGNED,
    PRIMARY KEY (tenant_id,provider,carrier_account,label),
    FOREIGN KEY (tenant_id,order_id) REFERENCES mall_order(tenant_id,order_id),
    FOREIGN KEY (tenant_id,order_id,parcel_id) REFERENCES mall_parcel(tenant_id,order_id,parcel_id),
    CHECK ((label_role='GROUP_ONLY' AND parcel_id IS NULL) OR
           (label_role='PHYSICAL' AND parcel_id IS NOT NULL))
) ENGINE=InnoDB;

CREATE TABLE parcel_signed (
    tenant_id BIGINT UNSIGNED NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    parcel_id BIGINT UNSIGNED NOT NULL,
    first_label VARBINARY(64) NOT NULL,
    PRIMARY KEY (tenant_id,order_id,parcel_id),
    FOREIGN KEY (tenant_id,order_id,parcel_id) REFERENCES mall_parcel(tenant_id,order_id,parcel_id)
) ENGINE=InnoDB;
