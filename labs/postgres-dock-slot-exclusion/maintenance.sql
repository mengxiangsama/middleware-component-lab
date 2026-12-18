-- Optional extension to the current shared.sql. Install with writers stopped.
BEGIN;
-- Old vehicle-only triggers would silently omit this table. Check both writers.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT FROM pg_trigger WHERE tgrelid = 'shared.dock_slot'::regclass
    AND tgname = 'check_peak' AND tgenabled IN ('O', 'A')
    AND tgfoid = to_regprocedure('shared.check_load_peak()')
  ) OR NOT EXISTS (
    SELECT FROM pg_trigger WHERE tgrelid = 'shared.dock_capacity'::regclass
    AND tgenabled IN ('O', 'A') AND (
      (tgname = 'fixed_capacity' AND tgfoid = to_regprocedure('shared.fixed_capacity()'))
      OR (tgname = 'check_capacity_change' AND tgfoid = to_regprocedure('shared.check_resize_load()'))
    )
  ) THEN
    RAISE EXCEPTION 'maintenance requires current shared booking and capacity triggers'
      USING ERRCODE = '0A000';
  END IF;
END;
$$;
CREATE TABLE shared.dock_maintenance (
  LIKE shared.dock_slot INCLUDING DEFAULTS INCLUDING CONSTRAINTS,
  PRIMARY KEY (id),
  FOREIGN KEY (dock) REFERENCES shared.dock_capacity (dock),
  places integer NOT NULL CONSTRAINT positive_block CHECK (places > 0)
);
CREATE INDEX active_maintenance ON shared.dock_maintenance USING gist (dock, slot)
  WHERE NOT cancelled;

-- Two simultaneous one-place jobs really do consume two places.
CREATE OR REPLACE VIEW shared.dock_load AS
  SELECT dock, slot, 1 AS units FROM shared.dock_slot WHERE NOT cancelled
  UNION ALL
  SELECT dock, slot, places FROM shared.dock_maintenance WHERE NOT cancelled;

CREATE TRIGGER check_maintenance AFTER INSERT OR UPDATE ON shared.dock_maintenance
  FOR EACH ROW EXECUTE FUNCTION shared.check_load_peak();
COMMIT;
