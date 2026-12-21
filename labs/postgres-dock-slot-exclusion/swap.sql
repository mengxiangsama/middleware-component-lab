-- Install after btree_gist. This is an isolated example schema, not a live migration.
CREATE TABLE dock_swap_slot (
  id text PRIMARY KEY,
  dock text NOT NULL,
  slot tstzrange NOT NULL CHECK (
    NOT isempty(slot) AND NOT lower_inf(slot) AND NOT upper_inf(slot)
    AND isfinite(lower(slot)) AND isfinite(upper(slot))
    AND lower_inc(slot) AND NOT upper_inc(slot)
  ),
  revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
  cancelled boolean NOT NULL DEFAULT false,
  CONSTRAINT swap_no_overlap EXCLUDE USING gist (dock WITH =, slot WITH &&)
    WHERE (NOT cancelled) DEFERRABLE INITIALLY IMMEDIATE
);

-- The claim and immutable decision are private to the swap writer.
CREATE TABLE dock_swap_request (
  request_id text PRIMARY KEY,
  pair jsonb NOT NULL,
  decision jsonb
);
