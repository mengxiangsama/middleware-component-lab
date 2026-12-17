ALTER TABLE claim_side.intent MODIFY state ENUM('READY','IN_DOUBT','DONE','CANCELLED') NOT NULL;
CREATE TABLE claim_side.authorization_void (
    operation VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    decision_id VARBINARY(64) NOT NULL,
    FOREIGN KEY(operation) REFERENCES claim_side.intent(operation)
) ENGINE=InnoDB;
