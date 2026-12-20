CREATE TABLE order_receipt (
  order_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  member_id BIGINT UNSIGNED NOT NULL,
  request_key VARBINARY(64) NOT NULL,
  amount_cents INT UNSIGNED NOT NULL,
  UNIQUE KEY uq_request (member_id, request_key)
) ENGINE=InnoDB;
