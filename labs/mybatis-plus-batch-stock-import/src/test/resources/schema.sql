CREATE TABLE warehouse_stock (
    id BIGINT PRIMARY KEY,
    sku VARCHAR(40) NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    CONSTRAINT uk_warehouse_stock_sku UNIQUE (sku)
);
