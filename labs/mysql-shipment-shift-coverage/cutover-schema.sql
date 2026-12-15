CREATE TABLE warehouse_schedule (
    warehouse VARCHAR(24) PRIMARY KEY
) ENGINE=InnoDB;

CREATE TABLE schedule_epoch (
    warehouse VARCHAR(24) NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    from_at DATETIME(6) NOT NULL,
    PRIMARY KEY (warehouse, revision),
    UNIQUE KEY (warehouse, from_at),
    FOREIGN KEY (warehouse) REFERENCES warehouse_schedule(warehouse)
) ENGINE=InnoDB;

CREATE TABLE epoch_shift (
    warehouse VARCHAR(24) NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    shift_start DATETIME(6) NOT NULL,
    due_at DATETIME(6) NOT NULL,
    PRIMARY KEY (warehouse, revision, shift_start),
    FOREIGN KEY (warehouse, revision) REFERENCES schedule_epoch(warehouse, revision),
    CHECK (due_at > shift_start)
) ENGINE=InnoDB;

CREATE TABLE epoch_receipt (
    warehouse VARCHAR(24) NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    shift_start DATETIME(6) NOT NULL,
    unmatched_count BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (warehouse, revision, shift_start),
    FOREIGN KEY (warehouse, revision, shift_start) REFERENCES epoch_shift(warehouse, revision, shift_start)
) ENGINE=InnoDB;
