CREATE TABLE order_promotion_current (
    promotion_id BIGINT PRIMARY KEY,
    revision BIGINT UNSIGNED NOT NULL,
    threshold_basis ENUM('BEFORE_COUPON', 'AFTER_COUPON') NOT NULL,
    threshold_cent BIGINT UNSIGNED NOT NULL,
    amount_cent BIGINT UNSIGNED NOT NULL CHECK (amount_cent > 0)
) ENGINE=InnoDB;

CREATE TABLE promotion_checkout_order (
    buyer_id BIGINT NOT NULL,
    cart_id BIGINT NOT NULL,
    coupon_id BIGINT NULL,
    cart_revision BIGINT UNSIGNED NOT NULL,
    promotion_revision BIGINT UNSIGNED NOT NULL,
    threshold_basis ENUM('BEFORE_COUPON', 'AFTER_COUPON') NOT NULL,
    threshold_cent BIGINT UNSIGNED NOT NULL,
    amount_cent BIGINT UNSIGNED NOT NULL,
    subtotal_cent DECIMAL(40, 0) UNSIGNED NOT NULL,
    coupon_cent DECIMAL(40, 0) UNSIGNED NOT NULL,
    promotion_cent DECIMAL(40, 0) UNSIGNED NOT NULL,
    pay_cent DECIMAL(40, 0) UNSIGNED NOT NULL,
    PRIMARY KEY (buyer_id, cart_id),
    UNIQUE KEY one_order_per_coupon (buyer_id, coupon_id),
    FOREIGN KEY (buyer_id, cart_id) REFERENCES checkout_cart(buyer_id, cart_id),
    FOREIGN KEY (buyer_id, coupon_id) REFERENCES buyer_coupon(buyer_id, coupon_id),
    CHECK (pay_cent + coupon_cent + promotion_cent = subtotal_cent),
    CHECK ((coupon_id IS NULL AND coupon_cent = 0) OR (coupon_id IS NOT NULL AND coupon_cent > 0))
) ENGINE=InnoDB;
