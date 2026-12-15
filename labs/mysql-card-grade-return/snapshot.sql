CREATE TABLE snapshot_batch (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  base_id BIGINT UNSIGNED NULL,
  source_snapshot VARBINARY(80) NULL,
  state ENUM('STAGING','REJECTED','PUBLISHED') NOT NULL
) ENGINE=InnoDB;

CREATE TABLE snapshot_row (
  batch_id BIGINT UNSIGNED NOT NULL,
  listing_id VARCHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  score_bp INT NOT NULL,
  PRIMARY KEY(batch_id,listing_id),
  FOREIGN KEY (batch_id) REFERENCES snapshot_batch(id)
) ENGINE=InnoDB;

CREATE TABLE public_snapshot (
  id INT PRIMARY KEY,
  batch_id BIGINT UNSIGNED NOT NULL,
  FOREIGN KEY (batch_id) REFERENCES snapshot_batch(id)
) ENGINE=InnoDB;
