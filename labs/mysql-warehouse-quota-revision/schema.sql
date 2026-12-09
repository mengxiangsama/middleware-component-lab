CREATE TABLE quota_revision (
    revision BIGINT UNSIGNED PRIMARY KEY
) ENGINE=InnoDB;

CREATE TABLE warehouse_quota (
    revision BIGINT UNSIGNED NOT NULL,
    warehouse VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    max_units INT NOT NULL CHECK (max_units BETWEEN 1 AND 100),
    PRIMARY KEY (revision, warehouse),
    FOREIGN KEY (revision) REFERENCES quota_revision(revision)
) ENGINE=InnoDB;

CREATE TABLE active_quota (
    slot TINYINT PRIMARY KEY CHECK (slot = 1),
    revision BIGINT UNSIGNED NULL,
    FOREIGN KEY (revision) REFERENCES quota_revision(revision)
) ENGINE=InnoDB;

INSERT INTO active_quota VALUES (1, NULL);
