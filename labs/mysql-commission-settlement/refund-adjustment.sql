CREATE TABLE pending_commission (
    payment_id VARBINARY(64) PRIMARY KEY,
    promoter VARBINARY(64) NOT NULL,
    paid_minor BIGINT NOT NULL CHECK (paid_minor>0),
    rate_bps INT NOT NULL CHECK (rate_bps BETWEEN 0 AND 10000),
    refunded_minor BIGINT NOT NULL DEFAULT 0,
    net_minor BIGINT NOT NULL,
    lifecycle ENUM('PENDING','SETTLED') NOT NULL,
    CHECK (refunded_minor BETWEEN 0 AND paid_minor),
    CHECK (net_minor BETWEEN 0 AND paid_minor)
) ENGINE=InnoDB;

CREATE TABLE commission_refund_ledger (
    refund_id VARBINARY(64) PRIMARY KEY,
    payment_id VARBINARY(64) NOT NULL,
    refund_minor BIGINT NOT NULL CHECK (refund_minor>0),
    prior_net_minor BIGINT NOT NULL CHECK (prior_net_minor>=0),
    new_net_minor BIGINT NOT NULL,
    disposition ENUM('APPLIED','SETTLED_REVIEW') NOT NULL,
    CHECK (new_net_minor BETWEEN 0 AND prior_net_minor),
    CHECK (disposition <> 'SETTLED_REVIEW' OR new_net_minor = prior_net_minor),
    FOREIGN KEY (payment_id) REFERENCES pending_commission(payment_id)
) ENGINE=InnoDB;
