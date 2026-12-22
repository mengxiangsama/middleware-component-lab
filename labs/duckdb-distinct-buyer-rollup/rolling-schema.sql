-- One agreed catalog of paid orders, one currency, dates already normalized.
CREATE TABLE payment_order (
    order_id VARCHAR PRIMARY KEY,
    paid_day DATE,
    status VARCHAR NOT NULL,
    channel VARCHAR,
    member_id VARCHAR CHECK (member_id IS NULL OR trim(member_id) <> ''),
    amount_cents BIGINT NOT NULL,
    CHECK (status <> 'PAID' OR (paid_day IS NOT NULL AND amount_cents > 0))
);

-- Provided separately by the closing process. No seal means coverage is unknown.
CREATE TABLE day_seal (
    paid_day DATE PRIMARY KEY,
    expected_orders BIGINT NOT NULL CHECK (expected_orders >= 0)
);
CREATE TABLE approved_paid (
    order_id VARCHAR PRIMARY KEY,
    paid_day DATE NOT NULL,
    channel VARCHAR,
    member_id VARCHAR,
    amount_cents BIGINT NOT NULL CHECK (amount_cents > 0)
);
