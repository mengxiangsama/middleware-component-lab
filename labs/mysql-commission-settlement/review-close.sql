CREATE TABLE commission_refund_resolution (
    refund_id VARBINARY(64) PRIMARY KEY,
    reviewer VARBINARY(64) NOT NULL,
    evidence_ref VARBINARY(128) NOT NULL,
    decision ENUM('NO_RECOVERY') NOT NULL,
    closed_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    FOREIGN KEY (refund_id) REFERENCES commission_refund_ledger(refund_id)
) ENGINE=InnoDB;
