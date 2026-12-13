-- An unclosed pin holds a real FK reference to its generation.
-- A NULL revision is a finished-attempt tombstone, not an uninitialized pin.
CREATE TABLE quota_request_pin (
    pin_id BINARY(16) PRIMARY KEY,
    revision BIGINT UNSIGNED NULL,
    KEY quota_pin_generation (revision, pin_id),
    FOREIGN KEY (revision) REFERENCES quota_revision(revision) ON DELETE RESTRICT
) ENGINE=InnoDB;
