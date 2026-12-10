CREATE TABLE stock (
  sku INT PRIMARY KEY, remaining INT UNSIGNED NOT NULL
) ENGINE=InnoDB;
CREATE TABLE daily_use (
  member_id INT NOT NULL, sku INT NOT NULL, biz_day DATE NOT NULL,
  used INT UNSIGNED NOT NULL,
  PRIMARY KEY (member_id, sku, biz_day)
) ENGINE=InnoDB;
CREATE TABLE reservation (
  member_id INT NOT NULL, request_key VARCHAR(32) COLLATE utf8mb4_bin NOT NULL,
  sku INT NOT NULL, qty INT UNSIGNED NOT NULL CHECK(qty > 0),
  biz_day DATE NOT NULL, state ENUM('pending','cancelled','paid') NOT NULL,
  PRIMARY KEY (member_id, request_key)
) ENGINE=InnoDB;
