CREATE TABLE order_line (
 id VARCHAR(24) PRIMARY KEY,
 total_units INT NOT NULL,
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
 status ENUM('PENDING','FAILED','SUCCESS') NOT NULL,
 PRIMARY KEY(line_id,id),
 FOREIGN KEY(line_id) REFERENCES order_line(id)
);
INSERT INTO order_line (id,total_units,paid_cents) VALUES ('failure',3,1000),('late',3,1000);
