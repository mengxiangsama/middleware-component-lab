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
  PRIMARY KEY (buyer, req)
) ENGINE=InnoDB;
