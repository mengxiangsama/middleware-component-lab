-- Apply after incident.sql. Store both sides of a verified ticket conflict.
CREATE TABLE expiry_conflict (
    source_key VARBINARY(64) NOT NULL,
    event_id VARBINARY(64) NOT NULL,
    incoming_sha256 BINARY(32) NOT NULL,
    ticket_raw BLOB NOT NULL,
    incoming_raw BLOB NOT NULL,
    status ENUM('OPEN','REVIEWING','RESOLVED') NOT NULL DEFAULT 'OPEN',
    created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (source_key, event_id, incoming_sha256),
    FOREIGN KEY (source_key, event_id) REFERENCES expiry_ticket (source_key, event_id)
) ENGINE=InnoDB;
