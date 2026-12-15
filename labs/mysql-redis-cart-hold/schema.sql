CREATE TABLE stock (
    sku BIGINT PRIMARY KEY,
    total INT NOT NULL,
    free_qty INT NOT NULL,
    CHECK (free_qty BETWEEN 0 AND total)
) ENGINE=InnoDB;

CREATE TABLE cart_hold (
    sku BIGINT NOT NULL,
    member_id BIGINT NOT NULL,
    hold_id BIGINT NOT NULL,
    qty INT NOT NULL CHECK (qty BETWEEN 1 AND 1000),
    revision BIGINT NOT NULL CHECK (revision > 0),
    expires_ms BIGINT NOT NULL,
    active TINYINT DEFAULT 1 CHECK (active IS NULL OR active = 1),
    PRIMARY KEY (sku, member_id, hold_id),
    UNIQUE KEY one_live (sku, member_id, active),
    KEY due (active, expires_ms),
    FOREIGN KEY (sku) REFERENCES stock(sku)
) ENGINE=InnoDB;

CREATE TABLE edit_receipt (
    sku BIGINT NOT NULL,
    member_id BIGINT NOT NULL,
    request_id VARBINARY(64) NOT NULL,
    hold_id BIGINT NOT NULL,
    expected BIGINT NOT NULL,
    target_qty INT NOT NULL,
    accepted BIGINT NOT NULL,
    expires_ms BIGINT NOT NULL,
    PRIMARY KEY (sku, member_id, request_id),
    FOREIGN KEY (sku, member_id, hold_id) REFERENCES cart_hold(sku, member_id, hold_id)
) ENGINE=InnoDB;
