CREATE TABLE shipment (
  shipment_id BIGINT PRIMARY KEY, warehouse_id BIGINT NOT NULL,
  KEY (warehouse_id,shipment_id)
) ENGINE=InnoDB;
CREATE TABLE shipment_line (
  shipment_id BIGINT NOT NULL, line_no BIGINT NOT NULL CHECK (line_no > 0), cent INT NOT NULL,
  PRIMARY KEY (shipment_id,line_no)
) ENGINE=InnoDB;
CREATE TABLE export_job (
  job_id BIGINT PRIMARY KEY, warehouse_id BIGINT NOT NULL,
  selection_key BLOB NOT NULL,
  byte_sha BINARY(32), artifact MEDIUMBLOB
) ENGINE=InnoDB;
CREATE TABLE export_row (
  job_id BIGINT NOT NULL, shipment_id BIGINT NOT NULL, line_no BIGINT NOT NULL,
  cent INT,
  PRIMARY KEY(job_id,shipment_id,line_no),
  FOREIGN KEY(job_id) REFERENCES export_job(job_id)
) ENGINE=InnoDB;
