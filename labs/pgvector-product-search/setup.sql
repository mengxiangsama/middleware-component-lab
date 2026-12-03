CREATE EXTENSION vector;

CREATE TABLE catalog_product (
    sku text PRIMARY KEY,
    title text NOT NULL,
    shop_id text NOT NULL,
    warehouse_id text NOT NULL,
    active boolean NOT NULL,
    embedding vector(3) NOT NULL CHECK (vector_norm(embedding) > 0)
);

CREATE INDEX catalog_product_active_scope_idx
    ON catalog_product (shop_id, warehouse_id) WHERE active;

INSERT INTO catalog_product (sku, title, shop_id, warehouse_id, active, embedding) VALUES
    ('sku-seed', 'Carbon tripod', 'shop-a', 'east', true, '[1,0,0]'),
    ('sku-b', 'Travel support', 'shop-a', 'east', true, '[8,6,0]'),
    ('sku-a', 'Travel tripod', 'shop-a', 'east', true, '[4,3,0]'),
    ('sku-c', 'Desk camera stand', 'shop-a', 'east', true, '[3,4,0]'),
    ('sku-d', 'Camera pouch', 'shop-a', 'east', true, '[0,1,0]'),
    ('sku-other-shop', 'Another shop tripod', 'shop-b', 'east', true, '[1,0,0]'),
    ('sku-other-warehouse', 'West warehouse tripod', 'shop-a', 'west', true, '[1,0,0]'),
    ('sku-inactive', 'Archived tripod', 'shop-a', 'east', false, '[1,0,0]');
