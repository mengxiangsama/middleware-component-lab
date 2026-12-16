-- Apply once, after schema.sql. One database owns one fixed signup snapshot.
CREATE TABLE publication (
    release_id VARCHAR PRIMARY KEY CHECK (length(trim(release_id)) > 0),
    edition INTEGER NOT NULL CHECK (edition > 0),
    signup_from DATE NOT NULL,
    signup_until DATE NOT NULL CHECK (signup_until > signup_from),
    report_day DATE NOT NULL,
    day_n INTEGER NOT NULL CHECK (day_n IN (1, 3, 7, 14, 30))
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
