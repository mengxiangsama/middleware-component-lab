ALTER TABLE buyer_coupon
    ADD COLUMN validity ENUM('UNKNOWN','NO_EXPIRY','AT_TIME') NOT NULL DEFAULT 'UNKNOWN',
    ADD COLUMN expires_utc DATETIME(6) NULL,
    ADD CONSTRAINT tier_coupon_deadline CHECK (
      (validity = 'AT_TIME' AND expires_utc IS NOT NULL) OR
      (validity IN ('UNKNOWN','NO_EXPIRY') AND expires_utc IS NULL)
    );
