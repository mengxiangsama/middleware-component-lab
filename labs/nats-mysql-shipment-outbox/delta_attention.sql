-- One row per alternative that still needs attention, for a single shipment.
SELECT c.seq, r.units AS first_units, c.units AS alternative_units,
       CASE WHEN c.seq <= t.last_applied THEN COALESCE(d.chosen, r.units) END AS applied_units,
       CASE WHEN c.seq <= t.last_applied THEN 'LATE'
            WHEN c.seq = t.last_applied + 1 THEN 'REVIEW'
            ELSE 'WAIT_TURN' END AS action_needed
FROM delta_conflict AS c
JOIN received AS r ON r.id = c.id AND r.seq = c.seq
JOIN tally AS t ON t.id = c.id
LEFT JOIN delta_review AS d ON d.id = c.id AND d.seq = c.seq
WHERE c.id = %s
  AND (d.id IS NULL OR JSON_CONTAINS(d.candidates, CAST(c.units AS JSON)) = 0)
ORDER BY c.seq, c.units
