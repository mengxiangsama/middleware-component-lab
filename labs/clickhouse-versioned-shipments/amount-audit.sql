-- Insert each delivery, including duplicates. Never use ReplacingMergeTree for this raw audit.
CREATE TABLE IF NOT EXISTS shipment_amount_raw (
    shop_id UInt16,
    shipment_no String,
    revision UInt64,
    amount_cents UInt64,
    cancelled UInt8,
    CONSTRAINT revision_positive CHECK revision > 0,
    CONSTRAINT cancel_payload CHECK cancelled IN (0, 1) AND (cancelled = 0 OR amount_cents = 0)
)
ENGINE = MergeTree
ORDER BY (shop_id, shipment_no, revision);

CREATE VIEW IF NOT EXISTS shipment_amount_latest AS
SELECT shop_id, shipment_no, max(revision) AS latest_revision,
       argMax(tuple(value_count, sample), revision) AS latest
FROM
(
    SELECT shop_id, shipment_no, revision,
           uniqExact(tuple(amount_cents, cancelled)) AS value_count,
           min(tuple(amount_cents, cancelled)) AS sample
    FROM shipment_amount_raw
    GROUP BY shop_id, shipment_no, revision
)
GROUP BY shop_id, shipment_no;
