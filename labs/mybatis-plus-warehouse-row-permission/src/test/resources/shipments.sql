CREATE TABLE warehouse (
    warehouse_code VARCHAR(8) PRIMARY KEY,
    display_name VARCHAR(50) NOT NULL
);

CREATE TABLE shipment_order (
    id BIGINT PRIMARY KEY,
    warehouse_code VARCHAR(8) NOT NULL REFERENCES warehouse (warehouse_code),
    status VARCHAR(16) NOT NULL
);

INSERT INTO warehouse (warehouse_code, display_name) VALUES
    ('EAST', 'East Warehouse'),
    ('WEST', 'West Warehouse');

INSERT INTO shipment_order (id, warehouse_code, status) VALUES
    (101, 'EAST', 'READY'),
    (102, 'WEST', 'READY'),
    (103, 'EAST', 'PACKING'),
    (104, 'EAST', 'CANCELLED');
