-- Event identity in this fixture is globally unique and immutable.
-- All retries of an event/revision must have identical canonical content.
WITH
    toDateTime64({start_day:String}, 3, 'Asia/Shanghai') AS start_at,
    toDateTime64({end_day:String}, 3, 'Asia/Shanghai') AS end_at,
    latest AS (
        SELECT event_id, argMax(tuple(visited_at, page, nullIf(member_id, 0), valid), revision) AS fact
        FROM visit_revision
        GROUP BY event_id
    ),
    scoped AS (
        SELECT toDate(fact.1, 'Asia/Shanghai') AS day, fact.3 AS member_id
        FROM latest
        WHERE fact.1 >= start_at AND fact.1 < end_at
          AND fact.2 = {page:String} AND fact.4 = 1
    )
SELECT if(isNull(day), 'PERIOD', 'DAY') AS grain,
       day AS report_day,
       count() AS pv,
       countIf(isNull(member_id)) AS guest_pv,
       uniqExact(member_id) AS login_uv
FROM scoped
GROUP BY GROUPING SETS ((day), ())
ORDER BY grain, report_day
SETTINGS group_by_use_nulls = 1
