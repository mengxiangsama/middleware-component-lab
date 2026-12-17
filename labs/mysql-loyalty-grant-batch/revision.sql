CREATE TABLE batch_head (
  batch_id BIGINT PRIMARY KEY,
  approved_revision BIGINT NOT NULL
) ENGINE=InnoDB;
CREATE TABLE approved_line (
  batch_id BIGINT NOT NULL,
  revision BIGINT NOT NULL,
  member_id BIGINT NOT NULL,
  points BIGINT UNSIGNED NOT NULL CHECK (points > 0),
  PRIMARY KEY (batch_id, revision, member_id)
) ENGINE=InnoDB;
CREATE TABLE wallet (
  member_id BIGINT PRIMARY KEY,
  points BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;
-- In this example each member has at most one grant per business batch.
-- A revision replaces eligibility, not the original grant identity.
CREATE TABLE grant_receipt (
  batch_id BIGINT NOT NULL,
  member_id BIGINT NOT NULL,
  revision BIGINT NOT NULL,
  points BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (batch_id, member_id),
  FOREIGN KEY (batch_id,revision,member_id)
    REFERENCES approved_line (batch_id,revision,member_id)
) ENGINE=InnoDB;
