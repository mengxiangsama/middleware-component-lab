CREATE TABLE wallet (
    member_id BIGINT NOT NULL PRIMARY KEY,
    points BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;
CREATE TABLE eligible_grant (
    campaign_id BIGINT NOT NULL,
    rule_id BIGINT NOT NULL,
    member_id BIGINT NOT NULL,
    source_ref BIGINT NOT NULL,
    points BIGINT UNSIGNED NOT NULL CHECK (points > 0),
    PRIMARY KEY (campaign_id, rule_id, member_id, source_ref)
) ENGINE=InnoDB;
CREATE TABLE points_ledger (
    ledger_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    campaign_id BIGINT NOT NULL,
    rule_id BIGINT NOT NULL,
    member_id BIGINT NOT NULL,
    source_ref BIGINT NOT NULL,
    points BIGINT UNSIGNED NOT NULL CHECK (points > 0),
    UNIQUE KEY grant_identity (campaign_id, rule_id, member_id, source_ref),
    FOREIGN KEY (campaign_id, rule_id, member_id, source_ref)
      REFERENCES eligible_grant(campaign_id, rule_id, member_id, source_ref)
) ENGINE=InnoDB;
CREATE TABLE legacy_ledger (
    ledger_id BIGINT NOT NULL PRIMARY KEY,
    member_id BIGINT NOT NULL,
    points BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;
