-- Apply once after fixed-bays.sql. The existing receipt already holds the bay range.
CREATE TABLE fixed.choice (
    request_id text PRIMARY KEY REFERENCES fixed.receipt,
    dock text NOT NULL REFERENCES fixed.dock
);
