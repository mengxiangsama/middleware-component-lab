-- Install after schema.sql with writers paused. Existing receipts are completed copies.
ALTER TABLE copy_receipt
    ADD COLUMN state ENUM('PENDING','COPIED','STALE') NOT NULL DEFAULT 'COPIED';

-- Retain the last revision even when the product disappears. No cascading delete.
CREATE TABLE sku_revision (
    tenant_id INT NOT NULL,
    sku_id BIGINT NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant_id,sku_id)
) ENGINE=InnoDB;

INSERT INTO sku_revision (tenant_id,sku_id,revision)
    SELECT tenant_id,sku_id,1 FROM sku;

CREATE TRIGGER sku_insert_revision AFTER INSERT ON sku FOR EACH ROW
    INSERT INTO sku_revision (tenant_id,sku_id,revision) VALUES (NEW.tenant_id,NEW.sku_id,1)
    ON DUPLICATE KEY UPDATE revision=revision+1;

CREATE TRIGGER sku_update_revision AFTER UPDATE ON sku FOR EACH ROW
    INSERT INTO sku_revision (tenant_id,sku_id,revision) VALUES (NEW.tenant_id,NEW.sku_id,1)
    ON DUPLICATE KEY UPDATE revision=revision+1;
