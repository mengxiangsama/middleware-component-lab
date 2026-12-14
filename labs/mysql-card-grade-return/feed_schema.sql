CREATE TABLE feed_progress (
    source_key VARBINARY(32) PRIMARY KEY,
    last_page BIGINT UNSIGNED NOT NULL,
    page_hash BINARY(32) NULL
) ENGINE=InnoDB;

CREATE TABLE feed_event (
    source_key VARBINARY(32) NOT NULL,
    event_id VARBINARY(48) NOT NULL,
    canonical_fact VARBINARY(512) NOT NULL,
    PRIMARY KEY (source_key, event_id)
) ENGINE=InnoDB;
