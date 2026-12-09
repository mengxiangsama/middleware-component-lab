CREATE TABLE ship_task (
    id BIGINT UNSIGNED PRIMARY KEY,
    routing_state ENUM('READY','RUNNING','DONE') NOT NULL,
    next_claim_at DATETIME(6) NULL,
    worker VARBINARY(48) NULL,
    epoch BIGINT UNSIGNED NOT NULL DEFAULT 0,
    KEY runnable (next_claim_at, id),
    CHECK ((routing_state='READY' AND next_claim_at IS NOT NULL AND worker IS NULL AND epoch=0)
        OR (routing_state='RUNNING' AND next_claim_at IS NOT NULL AND worker IS NOT NULL AND epoch>0)
        OR (routing_state='DONE' AND next_claim_at IS NULL AND worker IS NOT NULL AND epoch>0))
) ENGINE=InnoDB;

CREATE TABLE ship_receipt (
    task_id BIGINT UNSIGNED PRIMARY KEY,
    epoch BIGINT UNSIGNED NOT NULL,
    receipt VARBINARY(80) NOT NULL,
    FOREIGN KEY (task_id) REFERENCES ship_task(id)
) ENGINE=InnoDB;
