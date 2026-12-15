-- Keep the record after an obsolete snapshot has been collected.
CREATE TABLE spend_publication_receipt (
    task_id VARBINARY(64) PRIMARY KEY,
    inviter BIGINT UNSIGNED NOT NULL,
    month_start DATE NOT NULL,
    expected_version BIGINT UNSIGNED NULL,
    published_version BIGINT UNSIGNED NOT NULL UNIQUE
) ENGINE=InnoDB;
