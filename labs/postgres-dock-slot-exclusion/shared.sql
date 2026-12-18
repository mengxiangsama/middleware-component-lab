-- Independent alternative, run after schema.sql on a fresh lab database.
CREATE SCHEMA shared;
CREATE TABLE shared.dock_capacity (
  dock text PRIMARY KEY,
  places integer NOT NULL CHECK (places > 0)
);

-- Copy the interval checks and defaults, not the single-place exclusion index.
CREATE TABLE shared.dock_slot (
  LIKE public.dock_slot INCLUDING DEFAULTS INCLUDING CONSTRAINTS,
  PRIMARY KEY (id),
  FOREIGN KEY (dock) REFERENCES shared.dock_capacity (dock)
);
CREATE INDEX active_shared_slot ON shared.dock_slot USING gist (dock, slot)
  WHERE NOT cancelled;
CREATE TABLE shared.dock_request (LIKE public.dock_request INCLUDING ALL);

-- A capacity change would need to recheck existing bookings under the same lock.
CREATE FUNCTION shared.fixed_capacity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'capacity changes require a separate migration' USING ERRCODE = '0A000';
END;
$$;
CREATE TRIGGER fixed_capacity BEFORE UPDATE OF places ON shared.dock_capacity
  FOR EACH ROW WHEN (OLD.places IS DISTINCT FROM NEW.places)
  EXECUTE FUNCTION shared.fixed_capacity();

-- Optional maintenance.sql adds weighted, time-limited losses to this view.
CREATE VIEW shared.dock_load AS
  SELECT dock, slot, 1 AS units FROM shared.dock_slot WHERE NOT cancelled;

-- Called in a new statement after the dock lock, for both booking and resizing.
CREATE FUNCTION shared.peak_use(p_dock text, p_window tstzrange)
RETURNS bigint LANGUAGE sql STABLE AS $$
  WITH spans AS (
    SELECT slot * p_window AS part, units FROM shared.dock_load
    WHERE dock = p_dock AND slot && p_window
  ), events AS (
    SELECT lower(part) AS t, units AS delta FROM spans
    UNION ALL
    SELECT upper(part), -units FROM spans
  ), occupancy AS (
    SELECT sum(sum(delta)) OVER (ORDER BY t) AS used FROM events GROUP BY t
  )
  SELECT coalesce(max(used), 0)::bigint FROM occupancy
$$;

CREATE FUNCTION shared.check_load_peak() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
DECLARE
  previous_dock text;
  capacity integer;
  peak bigint;
BEGIN
  IF current_setting('transaction_isolation') <> 'read committed' THEN
    RAISE EXCEPTION 'shared reservations require READ COMMITTED' USING ERRCODE = '25000';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    previous_dock := OLD.dock;
  END IF;

  -- Lock both ends of a transfer in stable order. Compatible with FK key-share.
  PERFORM 1 FROM shared.dock_capacity
    WHERE dock IN (previous_dock, NEW.dock) ORDER BY dock FOR NO KEY UPDATE;
  IF NEW.cancelled THEN
    RETURN NULL;
  END IF;

  -- New statements after the wait see the winner's commit and our own new row.
  SELECT places INTO STRICT capacity FROM shared.dock_capacity WHERE dock = NEW.dock;
  SELECT shared.peak_use(NEW.dock, NEW.slot) INTO peak;
  IF peak > capacity THEN
    RAISE EXCEPTION 'dock % would exceed capacity %', NEW.dock, capacity
      USING ERRCODE = '23514', CONSTRAINT = 'dock_capacity_peak';
  END IF;
  RETURN NULL;
END;
$$;

-- AFTER skips ON CONFLICT DO NOTHING and counts a moved reservation only once.
CREATE TRIGGER check_peak AFTER INSERT OR UPDATE ON shared.dock_slot
  FOR EACH ROW EXECUTE FUNCTION shared.check_load_peak();
