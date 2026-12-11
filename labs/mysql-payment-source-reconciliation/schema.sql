CREATE TABLE source_payment (
  source_name VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  local_ref VARCHAR(56) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL,
  amount_minor BIGINT NOT NULL CHECK (amount_minor > 0),
  paid_at_utc DATETIME(3) NULL,
  seen_at_utc DATETIME(3) NOT NULL,
  status ENUM('SUCCESS','PENDING','CLOSED') NOT NULL,
  PRIMARY KEY (source_name,local_ref)
) ENGINE=InnoDB;

-- Reference confirmed by the payment/reconciliation layer, not submitted by clients.
-- For this fixture each source identity receives at most one immutable mapping.
CREATE TABLE verified_identity (
  source_name VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  local_ref VARCHAR(56) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  provider VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  merchant VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  provider_ref VARCHAR(56) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  verified_at_utc DATETIME(3) NOT NULL,
  PRIMARY KEY (source_name,local_ref),
  FOREIGN KEY (source_name,local_ref) REFERENCES source_payment (source_name,local_ref)
) ENGINE=InnoDB;
