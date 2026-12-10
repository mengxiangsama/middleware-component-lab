CREATE TABLE refund_dispatch (
    payment_id BIGINT NOT NULL,
    request_key VARBINARY(32) NOT NULL,
    phase ENUM('FIRST_SEND','CHECK','DONE') NOT NULL DEFAULT 'FIRST_SEND',
    generation BIGINT UNSIGNED NOT NULL DEFAULT 0,
    lease_until DATETIME(6) NULL,
    PRIMARY KEY (payment_id, request_key),
    FOREIGN KEY (payment_id, request_key) REFERENCES refund_request(payment_id, request_key)
) ENGINE=InnoDB;
