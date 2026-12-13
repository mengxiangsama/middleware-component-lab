CREATE TABLE card_closing_snapshot (
    publication UInt64,
    received_cutoff_utc DateTime64(3,'UTC'),
    card_id UInt32,
    report_day Date,
    quote_state LowCardinality(String),
    price Nullable(Decimal(12,4)),
    quote_time_utc Nullable(DateTime64(3,'UTC')),
    quote_seq Nullable(UInt64)
) ENGINE=MergeTree
PARTITION BY publication
ORDER BY (publication, report_day, card_id)
