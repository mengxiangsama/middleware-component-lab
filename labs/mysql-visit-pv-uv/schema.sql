CREATE TABLE page_visit (
    event_id VARBINARY(64) PRIMARY KEY,
    page VARBINARY(24) NOT NULL,
    occurred_utc DATETIME(6) NOT NULL,
    member_id BIGINT UNSIGNED NULL CHECK (member_id > 0),
    INDEX by_page_time (page, occurred_utc)
) ENGINE=InnoDB;
