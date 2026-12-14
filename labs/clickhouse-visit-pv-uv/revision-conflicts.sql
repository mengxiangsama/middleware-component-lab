-- Only run on a sealed input, before any date, page, validity or latest-revision filter.
-- This source uses 0 and NULL for the same anonymous identity.
SELECT event_id, revision,
       uniqExact(tuple(visited_at, page, ifNull(member_id, toUInt64(0)), valid)) AS variants
FROM visit_revision
GROUP BY event_id, revision
HAVING variants > 1
ORDER BY event_id, revision
