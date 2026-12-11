CREATE TABLE payment_fact (
 provider VARCHAR(24) COLLATE utf8mb4_0900_bin NOT NULL,
 merchant VARCHAR(24) COLLATE utf8mb4_0900_bin NOT NULL,
 trade_ref VARCHAR(40) COLLATE utf8mb4_0900_bin NOT NULL,
 invitee BIGINT NOT NULL,
 paid_utc DATETIME(3),
 paid_cent BIGINT NOT NULL CHECK (paid_cent > 0),
 PRIMARY KEY (provider,merchant,trade_ref)
) ENGINE=InnoDB;

-- Published referral/rate history. New versions close the previous interval.
CREATE TABLE referral_version (
 version_id BIGINT PRIMARY KEY,
 invitee BIGINT NOT NULL,
 inviter BIGINT NOT NULL,
 rate_bps INT NOT NULL CHECK (rate_bps BETWEEN 0 AND 10000),
 valid_from DATETIME(3) NOT NULL,
 valid_until DATETIME(3) NOT NULL,
 CHECK (valid_from < valid_until),
 KEY ix_history (invitee,valid_from,valid_until)
) ENGINE=InnoDB;

CREATE TABLE referral_coverage (
 invitee BIGINT PRIMARY KEY,
 checked_from DATETIME(3) NOT NULL,
 checked_until DATETIME(3) NOT NULL,
 CHECK (checked_from < checked_until)
) ENGINE=InnoDB;

CREATE TABLE attribution (
 provider VARCHAR(24) COLLATE utf8mb4_0900_bin NOT NULL,
 merchant VARCHAR(24) COLLATE utf8mb4_0900_bin NOT NULL,
 trade_ref VARCHAR(40) COLLATE utf8mb4_0900_bin NOT NULL,
 result ENUM('EARNED','NO_REFERRAL','REVIEW') NOT NULL,
 reason VARCHAR(24),
 inviter BIGINT,
 version_id BIGINT,
 rate_bps INT,
 earned_cent BIGINT,
 PRIMARY KEY (provider,merchant,trade_ref),
 FOREIGN KEY (provider,merchant,trade_ref) REFERENCES payment_fact(provider,merchant,trade_ref),
 CHECK ((result='EARNED' AND reason IS NULL AND inviter IS NOT NULL AND version_id IS NOT NULL
                          AND rate_bps IS NOT NULL AND earned_cent IS NOT NULL AND earned_cent >= 0)
     OR (result='NO_REFERRAL' AND reason IS NULL AND inviter IS NULL AND version_id IS NULL
                              AND rate_bps IS NULL AND earned_cent IS NULL)
     OR (result='REVIEW' AND reason IS NOT NULL AND inviter IS NULL AND version_id IS NULL
                         AND rate_bps IS NULL AND earned_cent IS NULL))
) ENGINE=InnoDB;
