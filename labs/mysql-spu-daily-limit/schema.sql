CREATE TABLE variant (
  sku INT PRIMARY KEY, spu INT NOT NULL, remaining INT UNSIGNED NOT NULL
) ENGINE=InnoDB;
CREATE TABLE spu_usage (
  buyer INT NOT NULL, spu INT NOT NULL, biz_day DATE NOT NULL,
  used INT UNSIGNED NOT NULL,
  PRIMARY KEY (buyer, spu, biz_day)
) ENGINE=InnoDB;
CREATE TABLE checkout (
  buyer INT NOT NULL, req VARBINARY(32) NOT NULL, biz_day DATE NOT NULL,
  cart_lines JSON NOT NULL,
  state ENUM('PENDING','PAID','CANCELLED') NOT NULL DEFAULT 'PENDING',
  PRIMARY KEY (buyer, req)
) ENGINE=InnoDB;
CREATE TABLE checkout_spu_hold (
  buyer INT NOT NULL, req VARBINARY(32) NOT NULL,
  spu INT NOT NULL, qty INT UNSIGNED NOT NULL CHECK (qty > 0),
  PRIMARY KEY (buyer, req, spu),
  FOREIGN KEY (buyer, req) REFERENCES checkout (buyer, req)
) ENGINE=InnoDB;
