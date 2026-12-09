-- Beijing half-open date range. Page and event IDs are case-sensitive.
WITH
    toDateTime64({start_day:String}, 6, 'Asia/Shanghai') AS start_at,
    toDateTime64({end_day:String}, 6, 'Asia/Shanghai') AS end_at,
    scoped AS (
        SELECT day, event_id, member_id
        FROM (
            SELECT DISTINCT toDate(visited_at, 'Asia/Shanghai') AS day,
                   event_id, visited_at, nullIf(member_id, 0) AS member_id
            FROM page_visit
            WHERE page = {page:String} AND visited_at >= start_at AND visited_at < end_at
        )
    )
SELECT if(grouping(day) = 1, 'PERIOD', 'DAY') AS grain,
       if(grouping(day) = 1, NULL, day) AS report_day,
       count() AS pv,
       countIf(isNotNull(member_id)) AS login_pv,
       countIf(isNull(member_id)) AS guest_pv,
       uniqExact(member_id) AS login_uv
FROM scoped
GROUP BY GROUPING SETS ((day), ())
ORDER BY grain, report_day
