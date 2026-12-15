CREATE TABLE order_reservation (
    order_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    sku BIGINT NOT NULL,
    member_id BIGINT NOT NULL,
    request_id VARBINARY(64) NOT NULL,
    hold_id BIGINT NOT NULL,
    revision BIGINT NOT NULL,
    qty INT NOT NULL CHECK (qty BETWEEN 1 AND 1000),
    UNIQUE KEY original_request (sku, member_id, request_id),
    UNIQUE KEY once_per_hold (sku, member_id, hold_id),
    FOREIGN KEY (sku,member_id,hold_id) REFERENCES cart_hold(sku,member_id,hold_id)
) ENGINE=InnoDB;
