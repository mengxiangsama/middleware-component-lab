CREATE TABLE shipment_task (
    task_id BIGINT UNSIGNED PRIMARY KEY,
    status ENUM('READY','RUNNING','DONE') NOT NULL,
    not_before DATETIME(6) NOT NULL,
    KEY scan_pending (status, not_before, task_id)
) ENGINE=InnoDB;

-- One local synthetic business effect per stable task ID.
CREATE TABLE shipment_effect (
    task_id BIGINT UNSIGNED PRIMARY KEY,
    parcel_count INT UNSIGNED NOT NULL,
    FOREIGN KEY (task_id) REFERENCES shipment_task(task_id)
) ENGINE=InnoDB;
