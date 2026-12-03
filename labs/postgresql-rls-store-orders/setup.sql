BEGIN;

CREATE ROLE orders_owner NOLOGIN NOSUPERUSER NOBYPASSRLS;
CREATE ROLE shop_a LOGIN PASSWORD :'shop_a_password' NOSUPERUSER NOBYPASSRLS;
CREATE ROLE shop_b LOGIN PASSWORD :'shop_b_password' NOSUPERUSER NOBYPASSRLS;

CREATE SCHEMA shipment AUTHORIZATION orders_owner;
SET LOCAL ROLE orders_owner;

CREATE TABLE shipment.orders (
    order_id bigint PRIMARY KEY,
    shop_id text NOT NULL,
    status text NOT NULL
);

INSERT INTO shipment.orders (order_id, shop_id, status) VALUES
    (101, 'shop_a', 'PAID'),
    (202, 'shop_b', 'PACKED');

ALTER TABLE shipment.orders ENABLE ROW LEVEL SECURITY;

CREATE POLICY store_orders ON shipment.orders
    FOR ALL TO shop_a, shop_b
    USING (shop_id = current_user::text)
    WITH CHECK (shop_id = current_user::text);

GRANT USAGE ON SCHEMA shipment TO shop_a, shop_b;
GRANT SELECT, INSERT, UPDATE ON shipment.orders TO shop_a, shop_b;

COMMIT;
