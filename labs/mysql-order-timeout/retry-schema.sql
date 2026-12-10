CREATE TABLE close_retry (
    order_id BIGINT PRIMARY KEY,
    failures INT UNSIGNED NOT NULL,
    next_retry_at BIGINT NOT NULL,
    review_required BOOLEAN NOT NULL,
    last_reason VARCHAR(40) NOT NULL,
    FOREIGN KEY (order_id) REFERENCES shop_order(id)
) ENGINE=InnoDB;
