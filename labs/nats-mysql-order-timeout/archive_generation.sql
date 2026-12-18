-- Separate from the legacy table. Do not guess a generation for historical rows.
CREATE TABLE expiry_archive_evidence (
    source_key VARBINARY(64) NOT NULL,
    archive_name VARBINARY(64) NOT NULL,
    archive_label VARBINARY(64) NOT NULL,
    stream_created VARBINARY(64) NOT NULL,
    archive_seq BIGINT UNSIGNED NOT NULL CHECK (archive_seq > 0),
    advisory_subject VARBINARY(255) NOT NULL,
    reason ENUM('MALFORMED','MISSING_ID') NOT NULL,
    raw_payload BLOB NOT NULL,
    status ENUM('OPEN','REVIEWING','RESOLVED') NOT NULL DEFAULT 'OPEN',
    created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (source_key, archive_name, archive_label, stream_created, archive_seq)
) ENGINE=InnoDB;
