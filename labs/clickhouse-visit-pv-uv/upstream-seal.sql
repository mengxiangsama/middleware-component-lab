CREATE TABLE source_event (
    event_id BIGINT UNSIGNED NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    visited_at DATETIME(3) NOT NULL,
    page VARCHAR(32) NOT NULL,
    member_id BIGINT UNSIGNED NULL,
    valid TINYINT UNSIGNED NOT NULL CHECK (valid IN (0, 1)),
    PRIMARY KEY (event_id, revision)
) ENGINE=InnoDB;
CREATE TABLE source_day (day_on DATE PRIMARY KEY) ENGINE=InnoDB;
CREATE TABLE sealed_header (
    batch BIGINT UNSIGNED PRIMARY KEY,
    versions BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;
CREATE TABLE sealed_day (
    batch BIGINT UNSIGNED NOT NULL,
    day_on DATE NOT NULL,
    PRIMARY KEY (batch, day_on)
) ENGINE=InnoDB;
CREATE TABLE sealed_event (
    batch BIGINT UNSIGNED NOT NULL,
    event_id BIGINT UNSIGNED NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    visited_at DATETIME(3) NOT NULL,
    page VARCHAR(32) NOT NULL,
    member_id BIGINT UNSIGNED NULL,
    valid TINYINT UNSIGNED NOT NULL CHECK (valid IN (0, 1)),
    PRIMARY KEY (batch, event_id, revision)
) ENGINE=InnoDB;
