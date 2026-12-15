CREATE TABLE order_line (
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
 CHECK (
   (cents > 0 AND status IN ('PENDING','FAILED','SUCCESS') AND return_ref IS NULL)
   OR (cents = 0 AND status = 'AWAITING_RETURN' AND return_ref IS NULL)
   OR (cents = 0 AND status IN ('RETURNED_NO_CASH','RETURN_REJECTED')
       AND return_ref IS NOT NULL AND CHAR_LENGTH(TRIM(return_ref)) > 0)
 ),
 PRIMARY KEY(line_id,id),
 FOREIGN KEY(line_id) REFERENCES order_line(id)
);
INSERT INTO order_line (id,total_units,paid_cents) VALUES ('failure',3,1000),('late',3,1000);
