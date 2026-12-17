CREATE TABLE paid_coupon_order (
  id BIGINT PRIMARY KEY,
  payment_id VARBINARY(64) NOT NULL UNIQUE,
  paid_minor BIGINT NOT NULL CHECK(paid_minor > 0),
  refunded_minor BIGINT NOT NULL DEFAULT 0,
  coupon_id BIGINT NOT NULL,
  coupon_generation BIGINT NOT NULL,
  return_policy ENUM('NEVER','FULL_RETURN') NOT NULL,
  all_items_proof VARBINARY(64),
  return_result ENUM('READY','EXPIRED'),
  CHECK(refunded_minor BETWEEN 0 AND paid_minor)
) ENGINE=InnoDB;

CREATE TABLE paid_coupon_wallet (
  id BIGINT PRIMARY KEY,
  generation BIGINT NOT NULL,
  held_order BIGINT,
  state ENUM('USED','READY','EXPIRED') NOT NULL,
  expires_at DATETIME(6) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE confirmed_coupon_refund (
  payment_id VARBINARY(64) NOT NULL,
  refund_id VARBINARY(64) NOT NULL,
  amount_minor BIGINT NOT NULL CHECK(amount_minor > 0),
  PRIMARY KEY(payment_id, refund_id)
) ENGINE=InnoDB;
