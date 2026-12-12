CREATE TABLE member_gate (
    member_id BIGINT UNSIGNED PRIMARY KEY
) ENGINE=InnoDB;

CREATE TABLE accepted_payment (
    payment_id VARBINARY(64) PRIMARY KEY,
    member_id BIGINT UNSIGNED NOT NULL,
    product ENUM('mall','draw') NOT NULL,
    paid_at_utc DATETIME(6) NOT NULL,
    amount_cent BIGINT UNSIGNED NOT NULL,
    CHECK (amount_cent > 0)
) ENGINE=InnoDB;

CREATE TABLE member_first_day (
    member_id BIGINT UNSIGNED NOT NULL,
    scope_key ENUM('site','mall','draw') NOT NULL,
    day_local DATE NOT NULL,
    PRIMARY KEY (member_id, scope_key),
    KEY scope_day (scope_key, day_local)
) ENGINE=InnoDB;

CREATE TABLE first_day_impact (
    payment_id VARBINARY(64) NOT NULL,
    scope_key ENUM('site','mall','draw') NOT NULL,
    day_local DATE NOT NULL,
    PRIMARY KEY (payment_id, scope_key, day_local),
    FOREIGN KEY (payment_id) REFERENCES accepted_payment(payment_id)
) ENGINE=InnoDB;
