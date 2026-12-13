-- In addition to account/posting/ledger from verify.py and refund-adjustment.sql.
CREATE TABLE commission_account_refund (
    refund_id VARBINARY(64) PRIMARY KEY,
    before_minor BIGINT NOT NULL CHECK (before_minor >= 0),
    after_minor BIGINT NOT NULL,
    CHECK (after_minor BETWEEN 0 AND before_minor),
    FOREIGN KEY (refund_id) REFERENCES commission_refund_ledger(refund_id)
) ENGINE=InnoDB;

CREATE TABLE commission_payment_release (
    payment_id VARBINARY(64) PRIMARY KEY,
    released_minor BIGINT NOT NULL CHECK (released_minor >= 0),
    FOREIGN KEY (payment_id) REFERENCES pending_commission(payment_id)
) ENGINE=InnoDB;
