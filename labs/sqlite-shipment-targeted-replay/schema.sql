CREATE TABLE staged_parcel (
    account TEXT NOT NULL,
    request_id TEXT NOT NULL,
    parcel TEXT NOT NULL CHECK (length(parcel) > 0),
    units INTEGER NOT NULL CHECK (units > 0),
    PRIMARY KEY (account, request_id),
    UNIQUE (account, parcel)
) STRICT;
