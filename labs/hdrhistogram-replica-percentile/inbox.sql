-- One immutable roster per carrier and UTC epoch minute. Register before ingestion.
CREATE TABLE shipment_minute (
    channel text NOT NULL CHECK (channel <> ''),
    minute_id bigint NOT NULL,
    sources text[] NOT NULL CHECK (cardinality(sources) > 0),
    PRIMARY KEY (channel, minute_id)
);

-- The first accepted report and the first conflicting report are kept separately.
CREATE TABLE shipment_report (
    channel text NOT NULL,
    minute_id bigint NOT NULL,
    source_id text NOT NULL,
    within_limit bigint NOT NULL CHECK (within_limit >= 0),
    payload bytea NOT NULL,
    other_within bigint CHECK (other_within >= 0),
    other_payload bytea,
    PRIMARY KEY (channel, minute_id, source_id),
    FOREIGN KEY (channel, minute_id) REFERENCES shipment_minute,
    CHECK ((other_within IS NULL) = (other_payload IS NULL)),
    CHECK (other_within IS NULL OR other_within <> within_limit OR other_payload <> payload)
);
