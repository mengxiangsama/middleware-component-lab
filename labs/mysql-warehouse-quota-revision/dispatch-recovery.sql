CREATE TABLE dispatch_attempt (
    attempt_id BINARY(16) PRIMARY KEY,
    revision BIGINT UNSIGNED NOT NULL,
    state ENUM('ACTIVE','COMPLETE') NOT NULL
) ENGINE=InnoDB;

CREATE TABLE dispatch_result (
    attempt_id BINARY(16) PRIMARY KEY,
    revision BIGINT UNSIGNED NOT NULL,
    east_limit INT NOT NULL,
    west_limit INT NOT NULL,
    FOREIGN KEY (attempt_id) REFERENCES dispatch_attempt(attempt_id)
) ENGINE=InnoDB;
