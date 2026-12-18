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

-- Reserve the same (payment, request) namespace even for cash-only writers.
-- line-schema.sql additionally binds each non-cash return to its paid line.
CREATE TABLE zero_cash_return (
    payment_id BIGINT NOT NULL,
    request_key VARBINARY(32) NOT NULL,
    line_id BIGINT NOT NULL,
    quantity INT UNSIGNED NOT NULL CHECK (quantity > 0),
    state ENUM('AWAITING_RETURN','ACCEPTED','REFUSED') NOT NULL,
    receipt VARBINARY(64) NULL,
    PRIMARY KEY (payment_id, request_key),
    UNIQUE KEY one_decision_per_receipt (receipt),
    KEY returns_by_line (payment_id, line_id),
    CHECK ((state='AWAITING_RETURN' AND receipt IS NULL) OR
           (state IN ('ACCEPTED','REFUSED') AND receipt IS NOT NULL AND LENGTH(receipt)>0)),
    FOREIGN KEY (payment_id) REFERENCES captured_payment(payment_id)
) ENGINE=InnoDB;
