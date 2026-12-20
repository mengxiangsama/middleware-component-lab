CREATE TABLE member_guard (id INT PRIMARY KEY) ENGINE=InnoDB;
CREATE TABLE sku (
  id INT PRIMARY KEY, price_version INT NOT NULL,
  cents INT NOT NULL CHECK (cents >= 0), stock INT NOT NULL CHECK (stock >= 0)
) ENGINE=InnoDB;
CREATE TABLE receipt (
  member_id INT NOT NULL, request_key VARBINARY(80) NOT NULL,
  order_id CHAR(36) NOT NULL UNIQUE, sku INT NOT NULL,
  units INT NOT NULL CHECK (units > 0), quote_version INT NOT NULL,
  unit_cents INT NOT NULL, total_cents INT NOT NULL,
  PRIMARY KEY (member_id, request_key),
  FOREIGN KEY (member_id) REFERENCES member_guard(id),
  FOREIGN KEY (sku) REFERENCES sku(id)
) ENGINE=InnoDB;
INSERT INTO member_guard VALUES (11),(12);
INSERT INTO sku VALUES (7,1,1200,3);
