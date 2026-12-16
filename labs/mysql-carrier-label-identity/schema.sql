CREATE TABLE parcel (
  id INT PRIMARY KEY, signed BOOLEAN NOT NULL DEFAULT FALSE
) ENGINE=InnoDB;
CREATE TABLE allocation (
  parcel_id INT NOT NULL, line_id INT NOT NULL, qty INT NOT NULL,
  PRIMARY KEY (parcel_id,line_id), FOREIGN KEY (parcel_id) REFERENCES parcel(id)
) ENGINE=InnoDB;
CREATE TABLE label_issue (
  carrier VARBINARY(20) NOT NULL, acct VARBINARY(20) NOT NULL,
  label_ref VARBINARY(48) NOT NULL, tracking VARBINARY(48) NOT NULL,
  parcel_id INT NOT NULL,
  PRIMARY KEY (carrier,acct,label_ref),
  KEY tracking_history (carrier,acct,tracking),
  FOREIGN KEY (parcel_id) REFERENCES parcel(id)
) ENGINE=InnoDB;
CREATE TABLE receipt (
  carrier VARBINARY(20) NOT NULL, acct VARBINARY(20) NOT NULL,
  event_id VARBINARY(48) NOT NULL, label_ref VARBINARY(48),
  tracking VARBINARY(48) NOT NULL,
  outcome ENUM('matched','needs_review') NULL, parcel_id INT NULL,
  PRIMARY KEY (carrier,acct,event_id)
) ENGINE=InnoDB;

INSERT INTO parcel (id) VALUES (1),(2),(3),(4),(5);
INSERT INTO allocation VALUES (1,101,1),(1,102,2),(2,103,1),(3,104,1),(4,105,1),(5,106,1);
INSERT INTO label_issue VALUES
 ('C1','A','old','000123',1),('C1','A','new','000123',2),
 ('C2','A','old','000123',3),('C1','B','old','000123',4),
 ('C1','A','short','123',5);
