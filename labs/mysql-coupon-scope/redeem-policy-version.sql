-- Apply to the scoped-coupon checkout fixture, not a production migration.
ALTER TABLE coupon_policy ADD COLUMN revision BIGINT UNSIGNED NOT NULL DEFAULT 1;
ALTER TABLE checkout_order ADD COLUMN coupon_revision BIGINT UNSIGNED NOT NULL;
