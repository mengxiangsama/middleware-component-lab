CREATE TABLE shop_grant (
    tenant_id BIGINT NOT NULL,
    actor_id BIGINT NOT NULL,
    shop_id BIGINT NOT NULL,
    edition BIGINT UNSIGNED NOT NULL,
    active BOOLEAN NOT NULL,
    PRIMARY KEY (tenant_id, actor_id, shop_id)
) ENGINE=InnoDB;

CREATE TABLE export_source (
    tenant_id BIGINT NOT NULL,
    shop_id BIGINT NOT NULL,
    shipment_id BIGINT NOT NULL,
    PRIMARY KEY (tenant_id, shop_id, shipment_id)
) ENGINE=InnoDB;

CREATE TABLE export_job (
    tenant_id BIGINT NOT NULL,
    actor_id BIGINT NOT NULL,
    job_id BIGINT NOT NULL,
    shop_id BIGINT NOT NULL,
    edition BIGINT UNSIGNED NOT NULL,
    payload BLOB NULL,
    PRIMARY KEY (tenant_id, actor_id, job_id),
    FOREIGN KEY (tenant_id, actor_id, shop_id)
      REFERENCES shop_grant (tenant_id, actor_id, shop_id)
) ENGINE=InnoDB;
