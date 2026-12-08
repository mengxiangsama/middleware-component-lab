CREATE TABLE payment_attempt_snapshot (
    merchant_order_no VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    order_id BIGINT NOT NULL,
    channel VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    merchant VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    currency CHAR(3) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    amount_cents BIGINT NOT NULL CHECK (amount_cents > 0),
    FOREIGN KEY (order_id) REFERENCES purchase_order(order_id)
) ENGINE=InnoDB;

CREATE TABLE late_payment_review (
    channel VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    merchant VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    trade_no VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    merchant_order_no VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    amount_cents BIGINT NOT NULL CHECK (amount_cents > 0),
    currency CHAR(3) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    review_state ENUM('PENDING_REVIEW') NOT NULL DEFAULT 'PENDING_REVIEW',
    PRIMARY KEY (channel, merchant, trade_no),
    FOREIGN KEY (merchant_order_no) REFERENCES payment_attempt_snapshot(merchant_order_no)
) ENGINE=InnoDB;
