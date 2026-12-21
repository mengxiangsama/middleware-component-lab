-- Separate ledger structure for products that allow approved partial reversals.
CREATE TABLE wallet (
  wallet_id BIGINT PRIMARY KEY,
  balance_units BIGINT NOT NULL CHECK (balance_units >= 0)
) ENGINE=InnoDB;
CREATE TABLE partial_debit (
  wallet_id BIGINT NOT NULL, debit_id BIGINT NOT NULL,
  units BIGINT NOT NULL CHECK (units > 0),
  returned BIGINT NOT NULL DEFAULT 0,
  CONSTRAINT valid_return_budget CHECK (returned >= 0 AND returned <= units),
  PRIMARY KEY (wallet_id, debit_id),
  FOREIGN KEY (wallet_id) REFERENCES wallet(wallet_id)
) ENGINE=InnoDB;
CREATE TABLE approved_slice (
  wallet_id BIGINT NOT NULL, debit_id BIGINT NOT NULL, slice_id VARBINARY(32) NOT NULL,
  units BIGINT NOT NULL CHECK (units > 0),
  PRIMARY KEY (wallet_id, debit_id, slice_id),
  FOREIGN KEY (wallet_id, debit_id) REFERENCES partial_debit(wallet_id, debit_id)
) ENGINE=InnoDB;
CREATE TABLE posted_slice (
  wallet_id BIGINT NOT NULL, debit_id BIGINT NOT NULL, slice_id VARBINARY(32) NOT NULL,
  units BIGINT NOT NULL CHECK (units > 0),
  PRIMARY KEY (wallet_id, debit_id, slice_id),
  FOREIGN KEY (wallet_id, debit_id, slice_id)
    REFERENCES approved_slice(wallet_id, debit_id, slice_id)
) ENGINE=InnoDB;
