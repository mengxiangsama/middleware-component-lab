CREATE TABLE task_progress (
    tenant_id BIGINT UNSIGNED,
    member_id BIGINT UNSIGNED,
    task_instance_id BIGINT UNSIGNED,
    progress_units BIGINT UNSIGNED NOT NULL DEFAULT 0,
    units_per_round INT UNSIGNED NOT NULL CHECK (units_per_round > 0),
    PRIMARY KEY (tenant_id, member_id, task_instance_id)
) ENGINE=InnoDB;

CREATE TABLE progress_receipt (
    tenant_id BIGINT UNSIGNED,
    member_id BIGINT UNSIGNED,
    task_instance_id BIGINT UNSIGNED,
    producer VARBINARY(32) NOT NULL CHECK (LENGTH(producer) > 0),
    event_id VARBINARY(64) NOT NULL CHECK (LENGTH(event_id) > 0),
    delta BIGINT UNSIGNED NOT NULL CHECK (delta > 0),
    progress_after BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (tenant_id, member_id, task_instance_id, producer, event_id),
    FOREIGN KEY (tenant_id, member_id, task_instance_id)
        REFERENCES task_progress (tenant_id, member_id, task_instance_id)
) ENGINE=InnoDB;

CREATE TABLE unlocked_round (
    tenant_id BIGINT UNSIGNED,
    member_id BIGINT UNSIGNED,
    task_instance_id BIGINT UNSIGNED,
    round_no BIGINT UNSIGNED,
    producer VARBINARY(32) NOT NULL,
    event_id VARBINARY(64) NOT NULL,
    PRIMARY KEY (tenant_id, member_id, task_instance_id, round_no),
    FOREIGN KEY (tenant_id, member_id, task_instance_id, producer, event_id)
        REFERENCES progress_receipt (tenant_id, member_id, task_instance_id, producer, event_id)
) ENGINE=InnoDB;
