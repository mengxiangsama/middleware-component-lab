CREATE TABLE shipment_status (
    account TEXT NOT NULL,
    parcel TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    effective_ms INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('READY', 'VOID')),
    waybill TEXT,
    CHECK ((state = 'READY' AND waybill IS NOT NULL AND length(waybill) > 0)
           OR (state = 'VOID' AND waybill IS NULL)),
    PRIMARY KEY (account, parcel, revision)
) STRICT;
CREATE INDEX shipment_status_latest
    ON shipment_status(account, parcel, effective_ms DESC, revision DESC);
