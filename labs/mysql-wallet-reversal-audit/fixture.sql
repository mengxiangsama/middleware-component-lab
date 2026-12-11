CREATE TABLE wallet_cancel_target (
  wallet_id BIGINT NOT NULL,
  original_debit_id BIGINT NOT NULL,
  coverage_confirmed BOOLEAN NOT NULL DEFAULT 0 CHECK (coverage_confirmed IN (0,1)),
  PRIMARY KEY (wallet_id, original_debit_id)
) ENGINE=InnoDB;
CREATE TABLE wallet_entry (
  wallet_id BIGINT NOT NULL,
  entry_id BIGINT NOT NULL,
  entry_type ENUM('REDEEM_DEBIT','REVERSAL','TOPUP') NOT NULL,
  entry_status ENUM('PENDING','POSTED','FAILED') NOT NULL,
  units BIGINT NOT NULL CHECK (units > 0),
  reverses_entry_id BIGINT NULL,
  PRIMARY KEY (wallet_id, entry_id),
  KEY ix_reversal (wallet_id, reverses_entry_id, entry_type, entry_status)
) ENGINE=InnoDB;
INSERT INTO wallet_cancel_target (wallet_id, original_debit_id) VALUES (1,101),(1,102),(1,103),(1,104),(1,105),
  (1,106),(1,107),(1,108),(1,109),(1,110),(2,101);
UPDATE wallet_cancel_target SET coverage_confirmed = 1 WHERE original_debit_id <> 110;
INSERT INTO wallet_entry VALUES
  (1,101,'REDEEM_DEBIT','POSTED',8000,NULL),
  (1,102,'REDEEM_DEBIT','POSTED',8000,NULL),
  (1,103,'REDEEM_DEBIT','POSTED',8000,NULL),
  (1,104,'REDEEM_DEBIT','POSTED',8000,NULL),
  (1,106,'REDEEM_DEBIT','POSTED',8000,NULL),
  (1,107,'REDEEM_DEBIT','POSTED',8000,NULL),
  (1,108,'REDEEM_DEBIT','PENDING',8000,NULL),
  (1,109,'TOPUP','POSTED',8000,NULL),
  (1,110,'REDEEM_DEBIT','POSTED',8000,NULL),
  (2,101,'REDEEM_DEBIT','POSTED',6000,NULL),
  (1,201,'REVERSAL','POSTED',10000,101),
  (1,202,'REVERSAL','POSTED',8000,102),
  (1,203,'REVERSAL','POSTED',8000,102),
  (1,204,'REVERSAL','POSTED',5000,103),
  (1,205,'REVERSAL','PENDING',8000,104),
  (1,206,'REVERSAL','FAILED',8000,104),
  (1,207,'TOPUP','POSTED',8000,104),
  (1,208,'REVERSAL','POSTED',8000,105),
  (1,209,'REVERSAL','POSTED',8000,106),
  (1,210,'REVERSAL','POSTED',4000,107),
  (1,211,'REVERSAL','POSTED',4000,107),
  (1,212,'REVERSAL','POSTED',8000,108),
  (2,202,'REVERSAL','POSTED',6000,101);
