CREATE TABLE invitation (
    inviter BIGINT UNSIGNED NOT NULL,
    invitee BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (inviter, invitee)
) ENGINE=InnoDB;

CREATE TABLE paid_event (
    channel ENUM('MALL','BOX') NOT NULL,
    payment_id BIGINT UNSIGNED NOT NULL,
    inviter BIGINT UNSIGNED NOT NULL,
    invitee BIGINT UNSIGNED NOT NULL,
    paid_at_utc DATETIME(6) NOT NULL,
    spent_cent BIGINT UNSIGNED NOT NULL,
    credit_cent BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (channel, payment_id),
    KEY by_invitee_time (inviter,invitee,paid_at_utc),
    FOREIGN KEY (inviter,invitee) REFERENCES invitation(inviter,invitee)
) ENGINE=InnoDB;

CREATE TABLE ranking_version (
    version_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    inviter BIGINT UNSIGNED NOT NULL,
    month_start DATE NOT NULL,
    KEY by_month (inviter,month_start,version_id DESC)
) ENGINE=InnoDB;

CREATE TABLE ranking_row (
    version_id BIGINT UNSIGNED NOT NULL,
    invitee BIGINT UNSIGNED NOT NULL,
    paid BOOLEAN NOT NULL,
    spent_cent DECIMAL(40,0) UNSIGNED NOT NULL,
    credit_cent DECIMAL(40,0) UNSIGNED NOT NULL,
    PRIMARY KEY (version_id,invitee),
    KEY by_rank (version_id,spent_cent DESC,invitee DESC),
    KEY by_paid_rank (version_id,paid,spent_cent DESC,invitee DESC),
    FOREIGN KEY (version_id) REFERENCES ranking_version(version_id)
) ENGINE=InnoDB;

-- A row certifies a complete reporting month for the inviter and source.
CREATE TABLE monthly_source_ready (
    inviter BIGINT UNSIGNED NOT NULL,
    month_start DATE NOT NULL,
    channel ENUM('MALL','BOX') NOT NULL,
    PRIMARY KEY (inviter,month_start,channel)
) ENGINE=InnoDB;

CREATE TABLE spend_snapshot (
    version_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    inviter BIGINT UNSIGNED NOT NULL,
    month_start DATE NOT NULL,
    sources_ready BOOLEAN NOT NULL
) ENGINE=InnoDB;

CREATE TABLE spend_snapshot_row (
    version_id BIGINT UNSIGNED NOT NULL,
    invitee BIGINT UNSIGNED NOT NULL,
    spent_cent DECIMAL(40,0) UNSIGNED NOT NULL,
    credit_cent DECIMAL(40,0) UNSIGNED NOT NULL,
    spend_status ENUM('SPENT','UNSPENT','PENDING') NOT NULL,
    PRIMARY KEY (version_id,invitee),
    KEY status_rank (version_id,spend_status,credit_cent DESC,invitee DESC),
    FOREIGN KEY (version_id) REFERENCES spend_snapshot(version_id)
) ENGINE=InnoDB;
