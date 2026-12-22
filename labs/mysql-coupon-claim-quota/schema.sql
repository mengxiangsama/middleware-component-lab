CREATE TABLE campaign (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  issue_limit INT UNSIGNED NOT NULL,
  member_limit INT UNSIGNED NOT NULL,
  issued_count INT UNSIGNED NOT NULL DEFAULT 0,
  targeted TINYINT NOT NULL CHECK (targeted IN (0, 1, 2, 3, 4)),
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
  source_batch BIGINT UNSIGNED NULL,
  UNIQUE KEY original_request (tenant, campaign_id, request_id),
  UNIQUE KEY coupon_owner (coupon_id, tenant, campaign_id, member_id),
  FOREIGN KEY (tenant,campaign_id) REFERENCES campaign(tenant,campaign_id)
) ENGINE=InnoDB;

-- One current row per member. A targeted campaign must not infer eligibility from missing data.
CREATE TABLE campaign_audience (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL CHECK (member_id > 0),
  returning_user TINYINT NOT NULL CHECK (returning_user IN (0,1)),
  consent_version BIGINT UNSIGNED NOT NULL DEFAULT 1 CHECK (consent_version>0),
  consented TINYINT NOT NULL CHECK (consented IN (0,1)),
  refunded TINYINT NOT NULL CHECK (refunded IN (0,1)),
  test_user TINYINT NOT NULL CHECK (test_user IN (0,1)),
  blocked TINYINT NOT NULL CHECK (blocked IN (0,1)),
  PRIMARY KEY (tenant, campaign_id, member_id),
  FOREIGN KEY (tenant,campaign_id) REFERENCES campaign(tenant,campaign_id)
) ENGINE=InnoDB;

-- 0 = ordinary, 1 = current, 2 = local consent epoch, 3 = external event epoch, 4 = epoch with a confirmed head.
CREATE TRIGGER consent_transition BEFORE UPDATE ON campaign_audience
FOR EACH ROW SET NEW.consent_version =
  IF(NEW.tenant=OLD.tenant AND NEW.campaign_id=OLD.campaign_id AND NEW.member_id=OLD.member_id,
     OLD.consent_version + (NEW.consented <> OLD.consented), 0);

CREATE TRIGGER retain_consent BEFORE DELETE ON campaign_audience
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Withdraw consent instead of deleting the row';

-- One authority, contiguous positive sequence numbers per campaign member.
-- Include the value in the key: conflicting deliveries must both survive.
CREATE TABLE consent_event (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL,
  event_seq BIGINT UNSIGNED NOT NULL CHECK (event_seq>0),
  allowed TINYINT NOT NULL CHECK (allowed IN (0,1)),
  PRIMARY KEY (tenant,campaign_id,member_id,event_seq,allowed),
  FOREIGN KEY (tenant,campaign_id,member_id)
    REFERENCES campaign_audience(tenant,campaign_id,member_id)
) ENGINE=InnoDB;

CREATE TRIGGER fixed_consent_event BEFORE UPDATE ON consent_event
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Consent events are immutable';

CREATE TRIGGER retain_consent_event BEFORE DELETE ON consent_event
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Retain all consent events';

-- Independent source observations. Late arrivals keep the original observation time.
CREATE TABLE consent_head (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL,
  observed_ms BIGINT UNSIGNED NOT NULL CHECK (observed_ms BETWEEN 1 AND 253402300799999),
  head_seq BIGINT UNSIGNED NOT NULL CHECK (head_seq>0),
  PRIMARY KEY (tenant,campaign_id,member_id,observed_ms,head_seq),
  FOREIGN KEY (tenant,campaign_id,member_id)
    REFERENCES campaign_audience(tenant,campaign_id,member_id)
) ENGINE=InnoDB;

CREATE TRIGGER fixed_consent_head BEFORE UPDATE ON consent_head
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Consent observations are immutable';

CREATE TRIGGER retain_consent_head BEFORE DELETE ON consent_head
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Retain all consent observations';

-- One decision per new policy-4 coupon. Replays never refresh its evidence.
CREATE TABLE consent_grant_check (
  coupon_id BIGINT UNSIGNED PRIMARY KEY,
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL,
  observed_ms BIGINT UNSIGNED NOT NULL,
  head_seq BIGINT UNSIGNED NOT NULL,
  checked_ms BIGINT UNSIGNED NOT NULL,
  CHECK (checked_ms>=observed_ms AND checked_ms<observed_ms+60000),
  FOREIGN KEY (coupon_id,tenant,campaign_id,member_id)
    REFERENCES entitlement(coupon_id,tenant,campaign_id,member_id),
  FOREIGN KEY (tenant,campaign_id,member_id,observed_ms,head_seq)
    REFERENCES consent_head(tenant,campaign_id,member_id,observed_ms,head_seq)
) ENGINE=InnoDB;

CREATE TRIGGER fixed_grant_check BEFORE UPDATE ON consent_grant_check
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Do not rewrite a coupon decision';

CREATE TRIGGER retain_grant_check BEFORE DELETE ON consent_grant_check
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Keep coupon decisions';

CREATE TABLE audience_batch (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  batch_id BIGINT UNSIGNED NOT NULL CHECK (batch_id > 0),
  PRIMARY KEY (tenant, campaign_id, batch_id),
  FOREIGN KEY (tenant, campaign_id) REFERENCES campaign(tenant, campaign_id)
) ENGINE=InnoDB;

CREATE TABLE audience_candidate (
  tenant BIGINT UNSIGNED NOT NULL,
  campaign_id BIGINT UNSIGNED NOT NULL,
  batch_id BIGINT UNSIGNED NOT NULL,
  member_id BIGINT UNSIGNED NOT NULL,
  consent_version BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (tenant, campaign_id, batch_id, member_id),
  FOREIGN KEY (tenant, campaign_id, batch_id) REFERENCES audience_batch(tenant, campaign_id, batch_id),
  FOREIGN KEY (tenant, campaign_id, member_id) REFERENCES campaign_audience(tenant, campaign_id, member_id)
) ENGINE=InnoDB;

-- Changing issuance policy in place would let a caller bypass batch checks.
-- An invalid value fails the existing CHECK rather than silently changing policy.
CREATE TRIGGER retain_policy BEFORE UPDATE ON campaign
FOR EACH ROW SET NEW.targeted = IF(NEW.targeted=OLD.targeted, OLD.targeted, -1);

CREATE TRIGGER fixed_selection BEFORE UPDATE ON audience_candidate
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Create another batch instead of editing a candidate';

CREATE TRIGGER retain_selection BEFORE DELETE ON audience_candidate
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Keep the original candidate for retries';
