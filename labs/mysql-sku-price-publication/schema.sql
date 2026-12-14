CREATE TABLE spu (id BIGINT PRIMARY KEY) ENGINE=InnoDB;
CREATE TABLE sku (
    id BIGINT PRIMARY KEY,
    spu_id BIGINT NULL,
    gift_price DECIMAL(12,2) NOT NULL,
    KEY sku_by_spu (spu_id),
    FOREIGN KEY (spu_id) REFERENCES spu(id)
) ENGINE=InnoDB;
INSERT INTO spu VALUES (1),(2),(3);
INSERT INTO sku VALUES (101,NULL,88.88),(102,1,41.20),(103,1,13.00),
                       (201,2,9.95),(202,2,35.99),(301,3,80.00);
