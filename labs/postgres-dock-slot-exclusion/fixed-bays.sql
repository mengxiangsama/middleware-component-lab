-- Separate alternative after schema.sql. Freeze the approved layout before accepting requests.
BEGIN;
CREATE SCHEMA fixed;
CREATE TABLE fixed.dock (dock text PRIMARY KEY);
CREATE TABLE fixed.layout (
    dock text REFERENCES fixed.dock,
    bays int4range NOT NULL,
    PRIMARY KEY (dock, bays),
    CHECK (NOT isempty(bays) AND NOT lower_inf(bays) AND NOT upper_inf(bays)
           AND lower(bays) >= 1 AND upper(bays) - lower(bays) IN (1, 2))
);

-- Only approved pairs can be assigned. Consecutive numbers may straddle an aisle.
CREATE TABLE fixed.reservation (
    LIKE public.dock_slot INCLUDING DEFAULTS INCLUDING CONSTRAINTS,
    PRIMARY KEY (id),
    bays int4range NOT NULL,
    -- Maintenance blocks one registered position, including any pair that contains it.
    kind text NOT NULL DEFAULT 'truck',
    CONSTRAINT valid_bay_use CHECK (
        kind='truck' OR (kind='maintenance' AND upper(bays)-lower(bays)=1)
    ),
    FOREIGN KEY (dock, bays) REFERENCES fixed.layout,
    CONSTRAINT no_bay_overlap EXCLUDE USING gist
        (dock WITH =, bays WITH &&, slot WITH &&) WHERE (NOT cancelled)
);
CREATE TABLE fixed.receipt (
    LIKE public.dock_request INCLUDING ALL,
    assigned int4range
);
COMMIT;
