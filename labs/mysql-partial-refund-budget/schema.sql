CREATE TABLE captured_payment (
    payment_id BIGINT PRIMARY KEY,
    channel_trade VARBINARY(64) NOT NULL UNIQUE,
    currency CHAR(3) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    paid_cent BIGINT UNSIGNED NOT NULL CHECK (paid_cent > 0)
) ENGINE=InnoDB;

CREATE TABLE refund_request (
    payment_id BIGINT NOT NULL,
    request_key VARBINARY(32) NOT NULL,
    provider_ref VARBINARY(64) NOT NULL,
    amount_cent BIGINT UNSIGNED NOT NULL CHECK (amount_cent > 0),
    state ENUM('HELD','UNKNOWN','SUCCEEDED','REJECTED') NOT NULL,
    PRIMARY KEY (payment_id, request_key),
    UNIQUE KEY stable_provider_ref (provider_ref),
    KEY budget_state (payment_id, state),
    FOREIGN KEY (payment_id) REFERENCES captured_payment(payment_id)
) ENGINE=InnoDB;
