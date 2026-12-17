CREATE TABLE campaign (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  issue_limit INT UNSIGNED NOT NULL,
  member_limit INT UNSIGNED NOT NULL,
  issued_count INT UNSIGNED NOT NULL DEFAULT 0,
  targeted TINYINT NOT NULL CHECK (targeted IN (0, 1)),
  PRIMARY KEY (tenant, campaign_id),
  CHECK (issue_limit>0 AND member_limit>0 AND issued_count<=issue_limit)
) ENGINE=InnoDB;

CREATE TABLE member_claims (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL,
  claimed_count INT UNSIGNED NOT NULL,
  PRIMARY KEY (tenant, campaign_id, member_id),
  FOREIGN KEY (tenant,campaign_id) REFERENCES campaign(tenant,campaign_id),
  CHECK (claimed_count>0)
) ENGINE=InnoDB;

CREATE TABLE entitlement (
  coupon_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  request_id VARBINARY(64) NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL,
  UNIQUE KEY original_request (tenant, campaign_id, request_id),
  FOREIGN KEY (tenant,campaign_id) REFERENCES campaign(tenant,campaign_id)
) ENGINE=InnoDB;

-- One current row per member. A targeted campaign must not infer eligibility from missing data.
CREATE TABLE campaign_audience (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL CHECK (member_id > 0),
  returning_user TINYINT NOT NULL CHECK (returning_user IN (0,1)),
  consented TINYINT NOT NULL CHECK (consented IN (0,1)),
  refunded TINYINT NOT NULL CHECK (refunded IN (0,1)),
  test_user TINYINT NOT NULL CHECK (test_user IN (0,1)),
  blocked TINYINT NOT NULL CHECK (blocked IN (0,1)),
  PRIMARY KEY (tenant, campaign_id, member_id),
  FOREIGN KEY (tenant,campaign_id) REFERENCES campaign(tenant,campaign_id)
) ENGINE=InnoDB;
