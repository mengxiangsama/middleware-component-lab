CREATE TABLE category_orders (
    shop_id String,
    order_id String,
    product_id UInt64,
    created_ms UInt64,
    paid_cent UInt64
) ENGINE = Memory;

CREATE TABLE catalog_current (
    shop_id String,
    product_id UInt64,
    display_type UInt8,
    version UInt64
) ENGINE = ReplacingMergeTree(version) ORDER BY (shop_id, product_id);

CREATE TABLE catalog_history (
    shop_id String,
    product_id UInt64,
    valid_from_ms UInt64,
    valid_to_ms UInt64,
    display_type UInt8
) ENGINE = MergeTree ORDER BY (shop_id, product_id, valid_from_ms);

-- t = 1796976000000 milliseconds (2026-12-11 16:00:00 Asia/Shanghai).
-- A changes from 2 to 3, B changes from 3 to 2. C has a current row but no history.
INSERT INTO category_orders VALUES
    ('demo','A-before',101,1796975999999,700),
    ('demo','A-boundary',101,1796976000000,500),
    ('demo','B-before',102,1796975999999,400),
    ('demo','B-after',102,1796976000001,200),
    ('demo','C-missing',103,1796976000001,300),
    ('demo','earlier',102,1796889599999,9000),
    ('demo','end-exclusive',102,1797148800000,9000),
    ('other','outside-shop',103,1796976000000,9000);

INSERT INTO catalog_current VALUES
    ('demo',101,2,1),('demo',102,3,1),('demo',103,3,1),
    ('other',101,2,1),('other',103,2,1);

INSERT INTO catalog_current VALUES
    ('demo',101,3,2),('demo',102,2,2);

INSERT INTO catalog_history VALUES
    ('demo',101,1796889600000,1796976000000,2),
    ('demo',101,1796976000000,1797062400000,3),
    ('demo',102,1796889600000,1796976000000,3),
    ('demo',102,1796976000000,1797062400000,2),
    ('other',101,1796889600000,1797062400000,2),
    ('other',103,1796889600000,1797062400000,2);
