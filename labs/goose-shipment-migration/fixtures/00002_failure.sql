-- +goose Up
ALTER TABLE shipment ADD COLUMN tracking_status TEXT NOT NULL DEFAULT 'PENDING';
INSERT INTO shipment (id, status, tracking_status) VALUES (101, 'READY', 'PENDING_LABEL');
