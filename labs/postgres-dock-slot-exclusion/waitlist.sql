-- Separate single-bay pool. Install after schema.sql for btree_gist and the receipt shape.
CREATE SCHEMA standby;
CREATE TABLE standby.dock (id text PRIMARY KEY);
CREATE TABLE standby.dock_request (LIKE public.dock_request INCLUDING ALL);

-- A queue entry keeps its identity when promoted. Only a confirmed truck occupies space.
CREATE TABLE standby.reservation (
    id text PRIMARY KEY,
    dock text NOT NULL REFERENCES standby.dock(id),
    slot tstzrange NOT NULL,
    ticket bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    state text NOT NULL CHECK (state IN ('WAITING','BOOKED','WITHDRAWN','EXPIRED','CANCELLED')),
    CHECK (NOT isempty(slot) AND NOT lower_inf(slot) AND NOT upper_inf(slot)
           AND isfinite(lower(slot)) AND isfinite(upper(slot))
           AND lower_inc(slot) AND NOT upper_inc(slot)),
    CONSTRAINT standby_no_overlap EXCLUDE USING gist (dock WITH =, slot WITH &&)
        WHERE (state = 'BOOKED')
);
CREATE INDEX standby_queue ON standby.reservation (dock, ticket) WHERE state = 'WAITING';
