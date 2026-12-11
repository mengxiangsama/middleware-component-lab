CREATE TABLE wallet (
  wallet_id BIGINT PRIMARY KEY,
  balance_units BIGINT NOT NULL CHECK (balance_units >= 0)
) ENGINE=InnoDB;

CREATE TABLE redeem_debit (
  wallet_id BIGINT NOT NULL,
  debit_id BIGINT NOT NULL,
  units BIGINT NOT NULL CHECK (units > 0),
  cancel_approved BOOLEAN NOT NULL DEFAULT FALSE CHECK (cancel_approved IN (0,1)),
  PRIMARY KEY (wallet_id, debit_id),
  FOREIGN KEY (wallet_id) REFERENCES wallet(wallet_id)
) ENGINE=InnoDB;

-- One posted credit per original debit, not one per request.
CREATE TABLE reversal_credit (
  wallet_id BIGINT NOT NULL,
  debit_id BIGINT NOT NULL,
  units BIGINT NOT NULL CHECK (units > 0),
  initial_request VARCHAR(40) NOT NULL,
  PRIMARY KEY (wallet_id, debit_id),
  FOREIGN KEY (wallet_id, debit_id) REFERENCES redeem_debit(wallet_id, debit_id)
) ENGINE=InnoDB;
