ALTER TABLE spend_snapshot
    ADD COLUMN retired_at DATETIME(6) NULL,
    ADD UNIQUE KEY scoped_version (inviter, month_start, version_id);

CREATE TABLE spend_current (
    inviter BIGINT UNSIGNED NOT NULL,
    month_start DATE NOT NULL,
    version_id BIGINT UNSIGNED NULL,
    PRIMARY KEY(inviter, month_start),
    FOREIGN KEY (inviter, month_start, version_id)
        REFERENCES spend_snapshot(inviter, month_start, version_id)
        ON DELETE RESTRICT
) ENGINE=InnoDB;
