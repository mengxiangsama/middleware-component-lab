ALTER TABLE shipment_outbox
  ADD COLUMN retry_at BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN failures INT UNSIGNED NOT NULL DEFAULT 0,
  ADD COLUMN parked BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN last_failure VARCHAR(40) NULL,
  ADD KEY retry_queue(sent, parked, retry_at, event_id);
