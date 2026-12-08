CREATE TABLE checkout_line (
    buyer_id BIGINT NOT NULL,
    cart_id BIGINT NOT NULL,
    line_id BIGINT NOT NULL,
    spu_id BIGINT NOT NULL,
    unit_price_cent BIGINT UNSIGNED NOT NULL,
    quantity INT UNSIGNED NOT NULL CHECK (quantity > 0),
    selected BOOLEAN NOT NULL CHECK (selected IN (0, 1)),
    PRIMARY KEY (buyer_id, cart_id, line_id)
) ENGINE=InnoDB;

CREATE TABLE coupon_policy (
    coupon_id BIGINT PRIMARY KEY,
    scope_mode ENUM('ALL', 'SPU') NOT NULL,
    threshold_cent BIGINT UNSIGNED NOT NULL,
    discount_cent BIGINT UNSIGNED NOT NULL CHECK (discount_cent > 0)
) ENGINE=InnoDB;

CREATE TABLE coupon_spu (
    coupon_id BIGINT NOT NULL,
    spu_id BIGINT NOT NULL,
    PRIMARY KEY (coupon_id, spu_id),
    FOREIGN KEY (coupon_id) REFERENCES coupon_policy(coupon_id)
) ENGINE=InnoDB;

CREATE TABLE buyer_coupon (
    buyer_id BIGINT NOT NULL,
    coupon_id BIGINT NOT NULL,
    PRIMARY KEY (buyer_id, coupon_id),
    FOREIGN KEY (coupon_id) REFERENCES coupon_policy(coupon_id)
) ENGINE=InnoDB;
