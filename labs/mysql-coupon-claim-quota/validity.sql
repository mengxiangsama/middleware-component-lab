CREATE TABLE validity_policy (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  revision BIGINT UNSIGNED NOT NULL CHECK (revision > 0),
  rolling_hours INT UNSIGNED NULL,
  fixed_end DATETIME(6) NULL,
  PRIMARY KEY (tenant, campaign_id),
  FOREIGN KEY (tenant, campaign_id) REFERENCES campaign(tenant, campaign_id),
  CHECK ((rolling_hours IS NOT NULL AND rolling_hours > 0 AND fixed_end IS NULL)
      OR (rolling_hours IS NULL AND fixed_end IS NOT NULL))
) ENGINE=InnoDB;

CREATE TABLE grant_validity (
  coupon_id BIGINT UNSIGNED PRIMARY KEY,
  rule_rev BIGINT UNSIGNED NOT NULL,
  accepted_utc DATETIME(6) NOT NULL,
  valid_until_utc DATETIME(6) NOT NULL,
  held_order BIGINT UNSIGNED NULL,
  FOREIGN KEY (coupon_id) REFERENCES entitlement(coupon_id),
  CHECK (valid_until_utc > accepted_utc)
) ENGINE=InnoDB;
