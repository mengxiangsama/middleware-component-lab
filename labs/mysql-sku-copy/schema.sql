CREATE TABLE sku (
    tenant_id INT NOT NULL,
    sku_id BIGINT NOT NULL CHECK (sku_id > 0),
    spu_id BIGINT NULL,
    barcode VARBINARY(32) NOT NULL,
    mall_cent INT NOT NULL,
    gift_cent INT NOT NULL,
    offer_type INT NOT NULL,
    PRIMARY KEY (tenant_id,sku_id),
    KEY barcode_candidates (tenant_id,barcode)
) ENGINE=InnoDB;

CREATE TABLE copy_receipt (
    tenant_id INT NOT NULL,
    operation_id VARBINARY(40) NOT NULL,
    plan JSON NOT NULL,
    PRIMARY KEY (tenant_id,operation_id)
) ENGINE=InnoDB;
