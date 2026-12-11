CREATE TABLE user_coupon (
  id BIGINT PRIMARY KEY,
  member_id BIGINT NOT NULL,
  template_id BIGINT NOT NULL,
  expires_at BIGINT NOT NULL,
  state ENUM('FREE','HELD','USED') NOT NULL DEFAULT 'FREE',
  held_order BIGINT NULL,
  generation BIGINT UNSIGNED NOT NULL DEFAULT 0,
  CHECK ((state='FREE' AND held_order IS NULL) OR
         (state IN ('HELD','USED') AND held_order IS NOT NULL))
) ENGINE=InnoDB;

CREATE TABLE sku_stock (
  id BIGINT PRIMARY KEY,
  available INT NOT NULL CHECK (available >= 0)
) ENGINE=InnoDB;

CREATE TABLE mall_order (
  id BIGINT PRIMARY KEY,
  member_id BIGINT NOT NULL,
  coupon_id BIGINT NOT NULL,
  coupon_generation BIGINT UNSIGNED NULL,
  sku_id BIGINT NOT NULL,
  units INT NOT NULL CHECK (units > 0),
  deadline BIGINT NOT NULL,
  status ENUM('DRAFT','PENDING','PAYMENT_UNKNOWN','PAID','CLOSED') NOT NULL,
  CHECK ((status='DRAFT' AND coupon_generation IS NULL) OR
         (status<>'DRAFT' AND coupon_generation IS NOT NULL))
) ENGINE=InnoDB;
