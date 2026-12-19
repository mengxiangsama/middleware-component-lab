CREATE TABLE freight_line (
    statement_id VARBINARY(24) NOT NULL,
    tracking_no VARBINARY(24) NOT NULL,
    fee_cents INT UNSIGNED NOT NULL,
    PRIMARY KEY (statement_id, tracking_no)
) ENGINE=InnoDB
