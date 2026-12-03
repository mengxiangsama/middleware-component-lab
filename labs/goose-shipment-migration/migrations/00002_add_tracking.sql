-- +goose Up
ALTER TABLE shipment ADD COLUMN tracking_status TEXT NOT NULL DEFAULT 'PENDING';
UPDATE shipment SET tracking_status = 'PENDING_LABEL' WHERE status = 'READY';

-- +goose Down
ALTER TABLE shipment DROP COLUMN tracking_status;
