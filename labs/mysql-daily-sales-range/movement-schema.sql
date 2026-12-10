CREATE TABLE order_intake (
    source_scope VARBINARY(24) NOT NULL,
    order_ref VARBINARY(32) NOT NULL,
    created_utc_ms BIGINT UNSIGNED NOT NULL,
    order_cent BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (source_scope,order_ref)
) ENGINE=InnoDB;

CREATE TABLE money_movement (
    source_scope VARBINARY(24) NOT NULL,
    movement_kind ENUM('CAPTURE','REFUND') NOT NULL,
    fact_ref VARBINARY(32) NOT NULL,
    order_ref VARBINARY(32) NOT NULL,
    result_state ENUM('SUCCESS','PENDING') NOT NULL,
    effective_utc_ms BIGINT UNSIGNED,
    amount_cent BIGINT UNSIGNED NOT NULL,
    first_observed_utc_ms BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (source_scope,movement_kind,fact_ref),
    INDEX ix_effective (source_scope,result_state,effective_utc_ms)
) ENGINE=InnoDB;
