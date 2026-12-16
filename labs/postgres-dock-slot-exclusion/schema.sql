CREATE EXTENSION btree_gist;

CREATE TABLE dock_slot (
  id text PRIMARY KEY,
  dock text NOT NULL,
  slot tstzrange NOT NULL,
  revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
  cancelled boolean NOT NULL DEFAULT false,
  CONSTRAINT half_open_finite CHECK (
    NOT isempty(slot) AND NOT lower_inf(slot) AND NOT upper_inf(slot)
    AND isfinite(lower(slot)) AND isfinite(upper(slot))
    AND lower_inc(slot) AND NOT upper_inc(slot)
  ),
  CONSTRAINT no_overlap EXCLUDE USING gist (dock WITH =, slot WITH &&)
    WHERE (NOT cancelled)
);

-- A new request and its final outcome are committed in the same transaction.
CREATE TABLE dock_request (
  request_id text PRIMARY KEY,
  payload jsonb NOT NULL,
  outcome text,
  applied_revision bigint
);
