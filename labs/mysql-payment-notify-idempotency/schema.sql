CREATE TABLE sale_order (
    id BIGINT UNSIGNED PRIMARY KEY,
    channel VARBINARY(16) NOT NULL,
    merchant VARBINARY(32) NOT NULL,
    currency BINARY(3) NOT NULL,
    expected_minor BIGINT UNSIGNED NOT NULL CHECK (expected_minor > 0),
    state ENUM('PENDING','PAID') NOT NULL DEFAULT 'PENDING'
) ENGINE=InnoDB;

CREATE TABLE pay_inbox (
    channel VARBINARY(16) NOT NULL,
    merchant VARBINARY(32) NOT NULL,
    notification VARBINARY(64) NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    trade VARBINARY(64) NOT NULL,
    currency BINARY(3) NOT NULL,
    amount_minor BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (channel,merchant,notification),
    FOREIGN KEY (order_id) REFERENCES sale_order(id)
) ENGINE=InnoDB;

CREATE TABLE pay_trade (
    channel VARBINARY(16) NOT NULL,
    merchant VARBINARY(32) NOT NULL,
    trade VARBINARY(64) NOT NULL,
    order_id BIGINT UNSIGNED NOT NULL,
    currency BINARY(3) NOT NULL,
    amount_minor BIGINT UNSIGNED NOT NULL,
    outcome ENUM('FIRST_PAYMENT','PENDING_REVIEW') NOT NULL,
    PRIMARY KEY (channel,merchant,trade),
    FOREIGN KEY (order_id) REFERENCES sale_order(id)
) ENGINE=InnoDB;

CREATE TABLE fulfillment_outbox (
    order_id BIGINT UNSIGNED PRIMARY KEY,
    channel VARBINARY(16) NOT NULL,
    merchant VARBINARY(32) NOT NULL,
    trade VARBINARY(64) NOT NULL,
    FOREIGN KEY (order_id) REFERENCES sale_order(id),
    FOREIGN KEY (channel,merchant,trade) REFERENCES pay_trade(channel,merchant,trade)
) ENGINE=InnoDB;
