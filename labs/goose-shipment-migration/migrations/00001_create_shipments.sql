-- +goose Up
CREATE TABLE shipment (
    id INTEGER PRIMARY KEY,
    status TEXT NOT NULL
);
INSERT INTO shipment (id, status) VALUES (101, 'READY');

-- +goose Down
DROP TABLE shipment;
