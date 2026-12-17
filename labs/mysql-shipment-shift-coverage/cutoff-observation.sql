-- One immutable observation per audit request. Do not treat this as a commit-time ledger.
CREATE TABLE shift_observation (
    request_id VARBINARY(64) PRIMARY KEY,
    warehouse VARCHAR(24) NOT NULL,
    shift_start DATETIME(6) NOT NULL,
    input_revision BIGINT UNSIGNED NOT NULL,
    due_at DATETIME(6) NOT NULL,
    before_read DATETIME(6) NOT NULL,
    after_read DATETIME(6) NOT NULL,
    observed_count BIGINT UNSIGNED,
    CHECK (before_read <= after_read)
) ENGINE=InnoDB;
