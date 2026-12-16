CREATE TABLE candidate (
  id INT PRIMARY KEY, category VARCHAR(16) NOT NULL, visible BOOLEAN NOT NULL
) ENGINE=InnoDB;
CREATE TABLE activity_snapshot (
  version BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  expires_at BIGINT NOT NULL, ordered_ids JSON NOT NULL
) ENGINE=InnoDB;
CREATE TABLE snapshot_receipt (
  viewer INT NOT NULL, request_key VARBINARY(64) NOT NULL,
  category VARBINARY(16) NOT NULL, page_size INT NOT NULL,
  version BIGINT UNSIGNED NULL,
  PRIMARY KEY (viewer, request_key)
) ENGINE=InnoDB;
