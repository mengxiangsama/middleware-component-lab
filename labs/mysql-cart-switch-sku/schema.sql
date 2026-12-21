CREATE TABLE cart_owner (
 tenant BIGINT NOT NULL, buyer BIGINT NOT NULL, generation BIGINT NOT NULL,
 PRIMARY KEY (tenant,buyer)
) ENGINE=InnoDB;
CREATE TABLE product_sku (
 tenant BIGINT NOT NULL, sku BIGINT NOT NULL, product BIGINT NOT NULL,
 listed BOOLEAN NOT NULL, stock INT NOT NULL CHECK(stock>=0), PRIMARY KEY (tenant,sku)
) ENGINE=InnoDB;
CREATE TABLE cart_line (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, tenant BIGINT NOT NULL, buyer BIGINT NOT NULL,
 generation BIGINT NOT NULL, sku BIGINT NOT NULL, qty INT NOT NULL CHECK(qty>0),
 rev BIGINT NOT NULL DEFAULT 1, UNIQUE KEY by_sku (tenant,buyer,generation,sku),
 FOREIGN KEY (tenant,buyer) REFERENCES cart_owner(tenant,buyer),
 FOREIGN KEY (tenant,sku) REFERENCES product_sku(tenant,sku)
) ENGINE=InnoDB;
CREATE TABLE switch_receipt (
 tenant BIGINT NOT NULL, buyer BIGINT NOT NULL, request_id VARBINARY(64) NOT NULL,
 generation BIGINT NOT NULL, from_line BIGINT NOT NULL, from_rev BIGINT NOT NULL,
 to_sku BIGINT NOT NULL, result_line BIGINT NOT NULL, qty INT NOT NULL,
 PRIMARY KEY (tenant,buyer,request_id)
) ENGINE=InnoDB;
INSERT INTO cart_owner VALUES (7,10,1),(7,20,1);
INSERT INTO product_sku VALUES (7,101,500,TRUE,0),(7,102,500,TRUE,4);
INSERT INTO cart_line(tenant,buyer,generation,sku,qty) VALUES
 (7,10,1,101,2),(7,10,1,102,3),(7,20,1,101,2),(7,20,1,102,3);
