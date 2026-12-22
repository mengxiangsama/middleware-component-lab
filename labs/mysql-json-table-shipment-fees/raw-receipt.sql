CREATE TABLE raw_fee_receipt (
    batch_id BIGINT PRIMARY KEY,
    original MEDIUMBLOB NOT NULL,
    normalized JSON NOT NULL,
    total_cents BIGINT NOT NULL
) ENGINE=InnoDB;
