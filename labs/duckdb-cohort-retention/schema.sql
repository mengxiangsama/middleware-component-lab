-- Fixed, complete signup snapshot. All dates are business dates in Asia/Shanghai.
CREATE TABLE signup (
    member_id VARCHAR PRIMARY KEY CHECK (length(trim(member_id)) > 0),
    signup_day DATE NOT NULL
);

-- One full file per edition, day and source. Zero rows is a valid delivery.
CREATE TABLE receipt (
    edition INTEGER CHECK (edition > 0),
    visit_day DATE,
    origin VARCHAR CHECK (origin IN ('app', 'web')),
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
