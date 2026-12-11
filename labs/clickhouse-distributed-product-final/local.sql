CREATE TABLE product_local (
    shop_id UInt64,
    sku_id UInt64,
    event_version UInt64,
    stock UInt32,
    deleted UInt8
) ENGINE = ReplacingMergeTree(event_version) ORDER BY (shop_id, sku_id);

CREATE TABLE mutable_key AS product_local
ENGINE = ReplacingMergeTree(event_version) ORDER BY (shop_id, sku_id, stock);

CREATE TABLE plain_local AS product_local
ENGINE = MergeTree ORDER BY (shop_id, sku_id);

CREATE VIEW product_local_latest AS
SELECT shop_id, sku_id, event_version, stock, deleted FROM product_local FINAL;

SYSTEM STOP MERGES product_local;
SYSTEM STOP MERGES mutable_key;
