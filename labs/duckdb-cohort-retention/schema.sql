-- Fixed, complete signup snapshot. All dates are business dates in Asia/Shanghai.
CREATE TABLE signup (
    member_id VARCHAR PRIMARY KEY CHECK (length(trim(member_id)) > 0),
    signup_day DATE NOT NULL
);

-- One immutable source calendar per database. Fixed App + web is the default.
CREATE TABLE source_span (
    origin VARCHAR CHECK (origin IN ('app', 'web', 'mini')),
    active_from DATE,
    inactive_from DATE NOT NULL CHECK (inactive_from > active_from),
    PRIMARY KEY (origin, active_from)
);
INSERT INTO source_span VALUES
    ('app', DATE '-infinity', DATE 'infinity'),
    ('web', DATE '-infinity', DATE 'infinity');

-- One full file per edition, day and source. Zero rows is a valid delivery.
CREATE TABLE receipt (
    edition INTEGER CHECK (edition > 0),
    visit_day DATE,
    origin VARCHAR CHECK (origin IN ('app', 'web', 'mini')),
    row_count BIGINT NOT NULL CHECK (row_count >= 0),
    digest VARCHAR NOT NULL,
    sealed_on DATE NOT NULL CHECK (sealed_on > visit_day),
    received_on DATE NOT NULL CHECK (received_on >= sealed_on),
    PRIMARY KEY (edition, visit_day, origin)
);

CREATE TABLE visits (
    edition INTEGER NOT NULL,
    visit_day DATE NOT NULL,
    origin VARCHAR NOT NULL,
    member_id VARCHAR NOT NULL CHECK (length(trim(member_id)) > 0),
    FOREIGN KEY (edition, visit_day, origin) REFERENCES receipt
);

-- Filter stale rows at read time too. Both publication and the live report use this view.
CREATE VIEW scheduled_receipt AS
SELECT r.* FROM receipt r
WHERE EXISTS (
    SELECT 1 FROM source_span s
    WHERE s.origin=r.origin AND r.visit_day>=s.active_from AND r.visit_day<s.inactive_from
);
