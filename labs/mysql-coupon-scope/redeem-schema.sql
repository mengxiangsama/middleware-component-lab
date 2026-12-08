CREATE TABLE checkout_cart (
    buyer_id BIGINT NOT NULL,
    cart_id BIGINT NOT NULL,
    revision BIGINT UNSIGNED NOT NULL DEFAULT 1,
    PRIMARY KEY (buyer_id, cart_id)
) ENGINE=InnoDB;

ALTER TABLE buyer_coupon ADD COLUMN used_cart_id BIGINT NULL;

CREATE TABLE checkout_order (
    buyer_id BIGINT NOT NULL,
    cart_id BIGINT NOT NULL,
    coupon_id BIGINT NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    subtotal_cent DECIMAL(40, 0) UNSIGNED NOT NULL,
    discount_cent DECIMAL(40, 0) UNSIGNED NOT NULL,
    pay_cent DECIMAL(40, 0) UNSIGNED NOT NULL,
    PRIMARY KEY (buyer_id, cart_id),
    UNIQUE KEY one_order_per_coupon (buyer_id, coupon_id),
    FOREIGN KEY (buyer_id, cart_id) REFERENCES checkout_cart(buyer_id, cart_id),
    FOREIGN KEY (buyer_id, coupon_id) REFERENCES buyer_coupon(buyer_id, coupon_id),
    CHECK (discount_cent > 0 AND pay_cent + discount_cent = subtotal_cent)
) ENGINE=InnoDB;
