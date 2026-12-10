CREATE TABLE payment_fact (
    payment_id BIGINT UNSIGNED PRIMARY KEY,
    status VARCHAR(12) NOT NULL,
    paid_epoch_s BIGINT UNSIGNED NOT NULL,
    amount_cent BIGINT UNSIGNED NOT NULL,
    INDEX ix_status_paid_at (status, paid_epoch_s)
) ENGINE=InnoDB;

CREATE TABLE date_dim (
    day_local DATE PRIMARY KEY
) ENGINE=InnoDB;
