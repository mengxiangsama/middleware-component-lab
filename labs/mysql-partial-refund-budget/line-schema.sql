CREATE TABLE paid_order_line (
    payment_id BIGINT NOT NULL,
    line_id BIGINT NOT NULL,
    quantity INT UNSIGNED NOT NULL CHECK (quantity > 0),
    gross_cent BIGINT UNSIGNED NOT NULL,
    coupon_cent BIGINT UNSIGNED NOT NULL,
    promotion_cent BIGINT UNSIGNED NOT NULL,
    net_cent BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (payment_id,line_id),
    CHECK (gross_cent = coupon_cent + promotion_cent + net_cent),
    FOREIGN KEY (payment_id) REFERENCES captured_payment(payment_id)
) ENGINE=InnoDB;

CREATE TABLE refund_line_claim (
    payment_id BIGINT NOT NULL,
    request_key VARBINARY(32) NOT NULL,
    line_id BIGINT NOT NULL,
    quantity INT UNSIGNED NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (payment_id,request_key),
    KEY claims_by_line (payment_id,line_id),
    FOREIGN KEY (payment_id,line_id) REFERENCES paid_order_line(payment_id,line_id),
    FOREIGN KEY (payment_id,request_key) REFERENCES refund_request(payment_id,request_key)
) ENGINE=InnoDB;

ALTER TABLE zero_cash_return
    ADD FOREIGN KEY (payment_id, line_id) REFERENCES paid_order_line(payment_id, line_id);
