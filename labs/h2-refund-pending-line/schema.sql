CREATE TABLE payment_budget (
 id VARCHAR(24) PRIMARY KEY,
 paid_cents BIGINT NOT NULL CHECK (paid_cents >= 0),
 prior_refunded_cents BIGINT NOT NULL DEFAULT 0 CHECK (prior_refunded_cents BETWEEN 0 AND paid_cents)
);
CREATE TABLE order_line (
 payment_id VARCHAR(24) NOT NULL REFERENCES payment_budget(id),
 id VARCHAR(24) PRIMARY KEY,
 total_units INT NOT NULL CHECK (total_units > 0),
 paid_cents INT NOT NULL,
 refunded_units INT NOT NULL DEFAULT 0,
 refunded_cents INT NOT NULL DEFAULT 0,
 pending_id VARCHAR(24),
 CHECK (refunded_units BETWEEN 0 AND total_units),
 CHECK (refunded_cents BETWEEN 0 AND paid_cents)
);
CREATE TABLE refund_attempt (
 line_id VARCHAR(24) NOT NULL,
 id VARCHAR(24) NOT NULL,
 units INT NOT NULL CHECK (units > 0),
 cents INT NOT NULL CHECK (cents >= 0),
 status ENUM('PENDING','FAILED','SUCCESS','AWAITING_RETURN','RETURNED_NO_CASH','RETURN_REJECTED') NOT NULL,
 return_ref VARCHAR(96) UNIQUE,
 is_batch BOOLEAN NOT NULL DEFAULT FALSE,
 part_ref VARCHAR(64) UNIQUE,
 CHECK (part_ref IS NULL OR (is_batch AND CHAR_LENGTH(TRIM(part_ref)) > 0)),
 CHECK (NOT is_batch OR cents > 0),
 CHECK (
   (cents > 0 AND status IN ('PENDING','FAILED','SUCCESS') AND return_ref IS NULL)
   OR (cents = 0 AND status = 'AWAITING_RETURN' AND return_ref IS NULL)
   OR (cents = 0 AND status IN ('RETURNED_NO_CASH','RETURN_REJECTED')
       AND return_ref IS NOT NULL AND CHAR_LENGTH(TRIM(return_ref)) > 0)
 ),
 PRIMARY KEY(line_id,id),
 FOREIGN KEY(line_id) REFERENCES order_line(id)
);
CREATE INDEX batch_lookup ON refund_attempt(id,is_batch);
CREATE INDEX line_payment ON order_line(payment_id);
INSERT INTO payment_budget (id,paid_cents) VALUES ('failure',1000),('late',1000);
INSERT INTO order_line (payment_id,id,total_units,paid_cents)
 VALUES ('failure','failure',3,1000),('late','late',3,1000);
