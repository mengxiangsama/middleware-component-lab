CREATE TABLE current_issue (
    parcel VARCHAR PRIMARY KEY,
    rev BIGINT NOT NULL CHECK (rev > 0),
    carrier VARCHAR NOT NULL,
    acct VARCHAR NOT NULL,
    issue_ref VARCHAR NOT NULL,
    tracking VARCHAR NOT NULL,
    byte_count INT NOT NULL CHECK (byte_count BETWEEN 1 AND 4096),
    digest VARCHAR(64) NOT NULL
);

CREATE TABLE spool (
    parcel VARCHAR NOT NULL REFERENCES current_issue(parcel),
    rev BIGINT NOT NULL,
    state VARCHAR NOT NULL CHECK (state IN ('READY', 'VOID')),
    payload VARBINARY(4096) NOT NULL,
    PRIMARY KEY (parcel, rev)
);
