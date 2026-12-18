-- Apply once to a fresh database after schema.sql. Fixed signups remain the default.
CREATE TABLE signup_snapshot (
    signup_version INTEGER PRIMARY KEY CHECK (signup_version > 0),
    signup_from DATE NOT NULL,
    signup_until DATE NOT NULL CHECK (signup_until > signup_from),
    row_count BIGINT NOT NULL CHECK (row_count >= 0),
    digest VARCHAR NOT NULL,
    sealed_on DATE NOT NULL CHECK (sealed_on >= signup_until),
    received_on DATE NOT NULL CHECK (received_on >= sealed_on)
);

CREATE TABLE signup_member (
    signup_version INTEGER REFERENCES signup_snapshot,
    member_id VARCHAR CHECK (length(trim(member_id)) > 0),
    signup_day DATE NOT NULL,
    PRIMARY KEY (signup_version, member_id)
);

CREATE TABLE publication (
    release_id VARCHAR PRIMARY KEY CHECK (length(trim(release_id)) > 0),
    edition INTEGER NOT NULL CHECK (edition > 0),
    signup_from DATE NOT NULL,
    signup_until DATE NOT NULL CHECK (signup_until > signup_from),
    report_day DATE NOT NULL,
    day_n INTEGER NOT NULL CHECK (day_n IN (1, 3, 7, 14, 30)),
    signup_version INTEGER REFERENCES signup_snapshot
);

CREATE TABLE published_cell (
    release_id VARCHAR REFERENCES publication,
    position_no INTEGER,
    signup_day DATE,
    target_day DATE,
    status VARCHAR NOT NULL,
    cohort_size HUGEINT NOT NULL,
    observed_signups HUGEINT,
    retained HUGEINT,
    pct DOUBLE,
    PRIMARY KEY (release_id, position_no)
);

-- The edition comes from publication. Capture only receipts visible to this report.
CREATE TABLE published_input (
    release_id VARCHAR REFERENCES publication,
    visit_day DATE,
    origin VARCHAR,
    row_count BIGINT NOT NULL,
    digest VARCHAR NOT NULL,
    sealed_on DATE NOT NULL,
    received_on DATE NOT NULL,
    PRIMARY KEY (release_id, visit_day, origin)
);
