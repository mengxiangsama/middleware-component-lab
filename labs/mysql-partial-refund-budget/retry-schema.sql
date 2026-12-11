ALTER TABLE refund_dispatch
    ADD COLUMN query_attempts INT UNSIGNED NOT NULL DEFAULT 0,
    ADD COLUMN next_check_at DATETIME(6) NULL,
    ADD COLUMN review_at DATETIME(6) NULL,
    ADD KEY recovery_scan (phase,review_at,next_check_at,lease_until,payment_id,request_key);
