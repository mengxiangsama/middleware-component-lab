-- Only for a single, indivisible 60-minute booking on a UTC hour boundary.
-- The end is always starts_at + interval '1 hour'. Clients cannot set another end.
CREATE TABLE dock_hour (
  id text PRIMARY KEY,
  dock text NOT NULL,
  starts_at timestamptz NOT NULL,
  cancelled boolean NOT NULL DEFAULT false,
  CONSTRAINT whole_hour CHECK (
    isfinite(starts_at)
    AND starts_at = date_bin(interval '1 hour', starts_at, timestamptz '2000-01-01 00:00+00')
  )
);

CREATE UNIQUE INDEX one_active_hour ON dock_hour(dock, starts_at) WHERE NOT cancelled;
