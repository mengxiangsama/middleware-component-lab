CREATE TABLE tenant_orders (
    id BIGINT PRIMARY KEY,
    tenant_id BIGINT NOT NULL,
    description VARCHAR(200) NOT NULL
);
