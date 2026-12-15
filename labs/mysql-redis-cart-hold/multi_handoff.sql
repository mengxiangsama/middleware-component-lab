CREATE TABLE checkout_member (
    member_id BIGINT PRIMARY KEY
) ENGINE=InnoDB;

CREATE TABLE multi_order (
    order_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    member_id BIGINT NOT NULL,
    request_id VARBINARY(64) NOT NULL,
    UNIQUE KEY member_request (member_id,request_id),
    UNIQUE KEY order_member (order_id,member_id),
    FOREIGN KEY (member_id) REFERENCES checkout_member(member_id)
) ENGINE=InnoDB;

CREATE TABLE multi_order_line (
    order_id BIGINT UNSIGNED NOT NULL,
    sku BIGINT NOT NULL,
    member_id BIGINT NOT NULL,
    hold_id BIGINT NOT NULL,
    revision BIGINT NOT NULL,
    qty INT NOT NULL CHECK (qty BETWEEN 1 AND 1000),
    PRIMARY KEY (order_id,sku),
    UNIQUE KEY once_per_hold (sku,member_id,hold_id),
    FOREIGN KEY (order_id,member_id) REFERENCES multi_order(order_id,member_id),
    FOREIGN KEY (sku,member_id,hold_id) REFERENCES cart_hold(sku,member_id,hold_id)
) ENGINE=InnoDB;
