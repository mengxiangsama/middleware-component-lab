CREATE DATABASE catalog_review CHARACTER SET utf8mb4;
USE catalog_review;
CREATE TABLE product (
  id BIGINT PRIMARY KEY, title VARCHAR(128) NOT NULL,
  rev BIGINT NOT NULL, category VARCHAR(24) NULL
) ENGINE=InnoDB;
CREATE TABLE category_rule (
  code VARCHAR(24) PRIMARY KEY, rule_rev BIGINT NOT NULL, active BOOLEAN NOT NULL,
  display_name VARCHAR(64) NOT NULL, parent_code VARCHAR(24) NOT NULL,
  example_title VARCHAR(128) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE preview (
  id BIGINT PRIMARY KEY, product_id BIGINT NOT NULL, product_rev BIGINT NOT NULL,
  category VARCHAR(24) NOT NULL, rule_rev BIGINT NOT NULL, approved_rev BIGINT NULL
) ENGINE=InnoDB;

INSERT INTO product VALUES (1,'球星签名收藏卡',4,NULL);
INSERT INTO category_rule VALUES
  ('cards',7,TRUE,'球星卡','sports','球星签名收藏卡'),
  ('toy',2,TRUE,'玩具','general','积木拼装小机器人'),
  ('beauty',1,TRUE,'美妆','general','清爽保湿滋润面霜');
