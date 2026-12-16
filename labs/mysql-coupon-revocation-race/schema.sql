CREATE TABLE coupon (
 tenant INT NOT NULL, id INT NOT NULL, owner_id INT NOT NULL,
 state ENUM('AVAILABLE','HELD','REVOKED') NOT NULL, order_id INT NULL,
 PRIMARY KEY (tenant,id),
 CHECK ((state='HELD' AND order_id IS NOT NULL) OR (state<>'HELD' AND order_id IS NULL))
) ENGINE=InnoDB;
CREATE TABLE checkout_order (
 tenant INT NOT NULL, id INT NOT NULL, coupon_id INT NOT NULL,
 PRIMARY KEY (tenant,id),
 FOREIGN KEY (tenant,coupon_id) REFERENCES coupon(tenant,id)
) ENGINE=InnoDB;
CREATE TABLE revoke_receipt (
 tenant INT NOT NULL, op_id VARBINARY(24) NOT NULL, coupon_id INT NOT NULL,
 outcome ENUM('REVOKED','HELD','ALREADY_REVOKED') NULL,
 PRIMARY KEY (tenant,op_id)
) ENGINE=InnoDB;
INSERT INTO coupon VALUES
 (1,100,42,'AVAILABLE',NULL),(1,101,42,'AVAILABLE',NULL),
 (1,102,42,'AVAILABLE',NULL),(2,100,42,'AVAILABLE',NULL);
