WITH
events AS
(
    SELECT DISTINCT receipt, member, toUInt16OrNull(raw_depth) AS depth
    FROM scroll_fact
    WHERE path = {page:String} AND function_id = 1009
      AND occurred >= {from_utc:DateTime} AND occurred < {until_utc:DateTime}
      AND match(raw_depth, '^[1-9][0-9]{0,2}$')
      AND toUInt16OrNull(raw_depth) BETWEEN 1 AND {max_screen:UInt64}
),
person_max AS
(
    SELECT member, max(depth) AS highest
    FROM events WHERE member IS NOT NULL AND member != 0 GROUP BY member
    UNION ALL SELECT toNullable(toUInt64(0)), toNullable(toUInt16(0))
)
SELECT metric, screen, logged_people, guest_events FROM
(
SELECT 'OBSERVED' AS metric, toUInt64(depth) AS screen,
       uniqExactIf(member, isNotNull(member) AND member != 0) AS logged_people,
       toNullable(countIf(isNull(member) OR member = 0)) AS guest_events
FROM events GROUP BY depth
UNION ALL
SELECT 'REACHED', number + 1,
       countIf(highest >= number + 1),
       CAST(NULL AS Nullable(UInt64))
FROM numbers({max_screen:UInt64}) AS thresholds CROSS JOIN person_max AS people GROUP BY number
)
ORDER BY metric, screen
