CREATE TABLE label (
    account TEXT NOT NULL,
    waybill TEXT NOT NULL CHECK (length(waybill) > 0),
    PRIMARY KEY (account, waybill)
);

CREATE TABLE intent (
    id TEXT PRIMARY KEY NOT NULL,
    expected_account TEXT NOT NULL,
    state TEXT NOT NULL,
    account TEXT,
    waybill TEXT,
    CHECK (
        (state = 'UNKNOWN' AND account IS NULL AND waybill IS NULL)
        OR
        (state = 'CREATED' AND account IS NOT NULL AND waybill IS NOT NULL
         AND account = expected_account)
    ),
    FOREIGN KEY (account, waybill) REFERENCES label(account, waybill)
);
CREATE INDEX intent_label ON intent(account, waybill);
