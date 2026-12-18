CREATE TABLE cart (
  buyer INT PRIMARY KEY, revision BIGINT UNSIGNED NOT NULL, quantity INT NOT NULL CHECK(quantity > 0)
) ENGINE=InnoDB;
CREATE TABLE quote (
  quote_id INT PRIMARY KEY, buyer INT NOT NULL, revision BIGINT UNSIGNED NOT NULL,
  quantity INT NOT NULL, unit_cents INT NOT NULL, expires_utc DATETIME(6) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE inventory (sku INT PRIMARY KEY, available INT NOT NULL CHECK(available >= 0)) ENGINE=InnoDB;
CREATE TABLE checkout_order (
  order_id INT AUTO_INCREMENT PRIMARY KEY, buyer INT NOT NULL,
  request_key VARCHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  quote_id INT NOT NULL, quantity INT NOT NULL, amount_cents INT NOT NULL,
  UNIQUE KEY (buyer, request_key), UNIQUE KEY (quote_id)
) ENGINE=InnoDB;
