-- Apply only after refund-adjustment.sql and refund-release.sql.
-- NULL means no trusted eligibility date. Do not backfill using callback arrival time.
ALTER TABLE pending_commission
    ADD COLUMN release_ready_at DATETIME(6) NULL,
    ADD KEY queue_due(lifecycle, release_ready_at, payment_id);
