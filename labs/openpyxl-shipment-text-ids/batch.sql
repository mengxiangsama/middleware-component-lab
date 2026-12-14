-- One trusted supplier and outbound batch identify one immutable receipt.
CREATE TABLE shipment_batch (
    supplier TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    digest TEXT NOT NULL,
    part_count INTEGER NOT NULL CHECK (part_count > 0),
    row_count INTEGER NOT NULL CHECK (row_count > 0),
    pieces INTEGER NOT NULL CHECK (pieces > 0),
    PRIMARY KEY (supplier, batch_id)
) WITHOUT ROWID;

CREATE TABLE shipment_entry (
    supplier TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    part_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal > 0),
    shipment_id TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (supplier, batch_id, part_id, ordinal),
    FOREIGN KEY (supplier, batch_id) REFERENCES shipment_batch (supplier, batch_id)
) WITHOUT ROWID;
