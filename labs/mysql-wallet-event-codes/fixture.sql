CREATE TABLE wallet_entry (
  id BIGINT PRIMARY KEY,
  tenant_id BIGINT NOT NULL,
  account_id BIGINT NOT NULL,
  event_code INT NOT NULL,
  currency CHAR(3) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  amount_minor BIGINT NOT NULL,
  booked_remark VARCHAR(200) NOT NULL,
  KEY report_scope (tenant_id, account_id, event_code, currency)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO wallet_entry VALUES
  (1,7,10,4,'CNY',500,'自助充值原备注'),
  (2,7,10,11,'CNY',100,'合作方代入账原备注'),
  (3,7,10,99,'CNY',30,'新来源原备注'),
  (4,7,10,4,'USD',20,'美元充值'),
  (5,8,10,4,'CNY',900,'其他租户'),
  (6,7,11,4,'CNY',800,'其他账户');
