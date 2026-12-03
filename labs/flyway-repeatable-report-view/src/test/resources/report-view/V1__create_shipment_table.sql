CREATE TABLE shipment_order (
    id BIGINT PRIMARY KEY,
    warehouse VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL,
    units INTEGER NOT NULL CHECK (units > 0)
);
