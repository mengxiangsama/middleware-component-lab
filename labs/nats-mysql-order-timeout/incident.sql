-- One ticket per original advisory in a trusted account/domain namespace.
CREATE TABLE expiry_ticket (
    source_key VARBINARY(64) NOT NULL,
    event_id VARBINARY(64) NOT NULL,
    stream_seq BIGINT UNSIGNED NOT NULL,
    raw_event BLOB NOT NULL,
    status ENUM('OPEN','REVIEWING','RESOLVED') NOT NULL DEFAULT 'OPEN',
    order_id BIGINT UNSIGNED NULL,
    PRIMARY KEY (source_key, event_id)
) ENGINE=InnoDB;
