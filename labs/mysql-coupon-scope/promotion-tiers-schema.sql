CREATE TABLE promotion_revision (
    promotion_id BIGINT NOT NULL,
    revision BIGINT NOT NULL,
    basis ENUM('BEFORE_COUPON','AFTER_COUPON') NOT NULL,
    PRIMARY KEY (promotion_id,revision)
) ENGINE=InnoDB;
CREATE TABLE promotion_tier (
    promotion_id BIGINT NOT NULL,
    revision BIGINT NOT NULL,
    threshold_cent BIGINT UNSIGNED NOT NULL,
    amount_cent BIGINT UNSIGNED NOT NULL CHECK (amount_cent > 0),
    PRIMARY KEY (promotion_id,revision,threshold_cent),
    FOREIGN KEY (promotion_id,revision) REFERENCES promotion_revision(promotion_id,revision)
) ENGINE=InnoDB;
CREATE TABLE promotion_active (
    promotion_id BIGINT PRIMARY KEY,
    revision BIGINT NOT NULL,
    FOREIGN KEY (promotion_id,revision) REFERENCES promotion_revision(promotion_id,revision)
) ENGINE=InnoDB;
