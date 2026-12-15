CREATE TABLE shift_plan (
    warehouse VARCHAR(24) NOT NULL,
    shift_start DATETIME(6) NOT NULL,
    due_at DATETIME(6) NOT NULL,
    input_revision BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (warehouse, shift_start),
    UNIQUE KEY receipt_scope (warehouse, shift_start, input_revision),
    CHECK (due_at > shift_start)
) ENGINE=InnoDB;

CREATE TABLE shift_receipt (
    warehouse VARCHAR(24) NOT NULL,
    shift_start DATETIME(6) NOT NULL,
    input_revision BIGINT UNSIGNED NOT NULL,
    unmatched_count BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (warehouse, shift_start),
    CONSTRAINT planned_scope FOREIGN KEY (warehouse, shift_start, input_revision)
        REFERENCES shift_plan (warehouse, shift_start, input_revision)
) ENGINE=InnoDB;
