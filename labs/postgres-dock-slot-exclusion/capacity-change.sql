-- Optional extension to shared.sql. Enable with writers paused and an audited initial capacity.
BEGIN;
ALTER TABLE shared.dock_capacity ADD COLUMN revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0);

CREATE TABLE shared.capacity_change_receipt (
  request_id text PRIMARY KEY,
  dock text NOT NULL,
  expected_revision bigint NOT NULL,
  requested_places integer NOT NULL CHECK (requested_places > 0),
  outcome text,
  applied_revision bigint
);

CREATE FUNCTION shared.check_capacity_change() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
DECLARE
  cutoff timestamptz;
  peak bigint;
BEGIN
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION 'capacity changes require READ COMMITTED' USING ERRCODE = '25000';
  END IF;
  IF NEW.revision <> OLD.revision + 1 THEN
    RAISE EXCEPTION 'capacity change needs next revision'
      USING ERRCODE = '23514', CONSTRAINT = 'dock_capacity_revision';
  END IF;
  -- The UPDATE already holds the same row lock that serializes bookings.
  -- Take a new snapshot in this VOLATILE trigger, not in the caller's earlier preview.
  cutoff := clock_timestamp();
  WITH spans AS (
    SELECT greatest(lower(slot), cutoff) AS start_at, upper(slot) AS end_at
    FROM shared.dock_slot WHERE dock = NEW.dock AND NOT cancelled AND upper(slot) > cutoff
  ), events AS (
    SELECT start_at AS t, 1 AS delta FROM spans
    UNION ALL
    SELECT end_at, -1 FROM spans
  ), occupancy AS (
    SELECT sum(sum(delta)) OVER (ORDER BY t) AS used FROM events GROUP BY t
  )
  SELECT coalesce(max(used),0) INTO peak FROM occupancy;
  IF peak > NEW.places THEN
    RAISE EXCEPTION 'dock % has committed peak % above requested capacity %', NEW.dock, peak, NEW.places
      USING ERRCODE = '23514', CONSTRAINT = 'dock_capacity_change_peak';
  END IF;
  RETURN NULL;
END;
$$;
DROP TRIGGER fixed_capacity ON shared.dock_capacity;
CREATE TRIGGER check_capacity_change AFTER UPDATE OF places, revision ON shared.dock_capacity
  FOR EACH ROW EXECUTE FUNCTION shared.check_capacity_change();
COMMIT;
