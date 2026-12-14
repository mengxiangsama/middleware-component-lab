-- Compare whole canonical version sets, including retractions and moves out of scope.
-- Match by payload too. Identical retries on either side count only once.
SELECT countIf(wanted = 1) AS declared,
       countIf(wanted = 1 AND seen = 0) AS missing,
       countIf(wanted = 0 AND seen = 1) AS extra
FROM (
    SELECT event_id, revision, visited_at, page, member, valid,
           max(is_expected) AS wanted, max(is_received) AS seen
    FROM (
        SELECT event_id, revision, visited_at, page, ifNull(member_id, toUInt64(0)) AS member,
               valid, 1 AS is_expected, 0 AS is_received
        FROM visit_expected
        UNION ALL
        SELECT event_id, revision, visited_at, page, ifNull(member_id, toUInt64(0)) AS member,
               valid, 0 AS is_expected, 1 AS is_received
        FROM visit_revision
    )
    GROUP BY event_id, revision, visited_at, page, member, valid
)
