-- A single table read produces both cards from one published table generation.
SELECT if(isNull(day), 'PERIOD', 'DAY') AS grain, day AS report_day,
       min(batch) AS batch, uniqExactMerge(login_members) AS login_uv
FROM uv_state.live
WHERE page = {page:String} AND day >= {start_day:Date} AND day < {end_day:Date}
GROUP BY GROUPING SETS ((day), ())
ORDER BY grain, report_day
SETTINGS group_by_use_nulls = 1
