-- Bind one request ID with psycopg. A historical result and today's slot
-- answer different questions, even when both display "01:15" locally.
SELECT r.outcome, r.applied_revision,
       r.payload #>> '{local,zone}' AS requested_zone,
       r.payload #>> '{local,start}' AS requested_start,
       r.payload #>> '{local,end}' AS requested_end,
       s.revision AS current_revision, s.cancelled,
       CASE WHEN NOT s.cancelled THEN s.dock END AS active_dock,
       CASE WHEN NOT s.cancelled THEN lower(s.slot) AT TIME ZONE 'UTC' END AS active_start_utc,
       CASE WHEN NOT s.cancelled THEN upper(s.slot) AT TIME ZONE 'UTC' END AS active_end_utc
FROM dock_request r
LEFT JOIN dock_slot s ON s.id = (r.payload ->> 'booking')
    -- A rejected new booking never acquired this ID. It may belong to another truck.
    AND (r.payload ->> 'action' = 'move' OR r.outcome = 'BOOKED')
WHERE r.request_id = %s AND r.payload ? 'local';
