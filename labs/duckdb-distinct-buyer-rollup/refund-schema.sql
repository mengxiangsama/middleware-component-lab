-- One row per canonical refund ID. Only a final success has a reportable day.
-- Keep unknown parents visible for reconciliation instead of dropping them in a join.
CREATE TABLE refund_fact (
    refund_id VARCHAR PRIMARY KEY CHECK (trim(refund_id) <> ''),
    order_id VARCHAR NOT NULL CHECK (trim(order_id) <> ''),
    state VARCHAR NOT NULL CHECK (state IN ('PENDING', 'FAILED', 'SUCCESS')),
    refund_day DATE,
    amount_cents BIGINT NOT NULL CHECK (amount_cents > 0),
    CHECK (state <> 'SUCCESS' OR refund_day IS NOT NULL)
);

-- Separate upstream attestation of the exact successes and the full calendar.
CREATE TABLE approved_refund (
    refund_id VARCHAR PRIMARY KEY CHECK (trim(refund_id) <> ''),
    order_id VARCHAR NOT NULL CHECK (trim(order_id) <> ''),
    refund_day DATE NOT NULL,
    amount_cents BIGINT NOT NULL CHECK (amount_cents > 0)
);

CREATE TABLE refund_day_seal (
    refund_day DATE PRIMARY KEY,
    expected_refunds BIGINT NOT NULL CHECK (expected_refunds >= 0)
);
