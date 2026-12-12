-- sort keeps one row per raw action. merge combines only explicit action keys.
-- Labels are presentation, not IDs. A rule key with conflicting targets stays visible.
WITH raw AS
(
    SELECT DISTINCT surface, function_id, action_id, event_id, happened_at, nullIf(member_id, 0) AS member
    FROM function_events
    WHERE happened_at >= toDateTime64({start_day:String}, 6, 'Asia/Shanghai')
      AND happened_at <  toDateTime64({end_day:String}, 6, 'Asia/Shanghai')
), rules AS
(
    SELECT surface, function_id, action_id,
           uniqExact(tuple(metric_key, display_name)) AS variants,
           min(tuple(metric_key, display_name)) AS target
    FROM function_rules
    GROUP BY surface, function_id, action_id
), tagged AS
(
    SELECT e.surface AS src, e.function_id AS fn, e.action_id AS act, e.member AS member,
           multiIf(r.variants = 0, 'unmapped', r.variants = 1, 'mapped', 'conflict') AS mapping,
           if(r.variants = 1, tupleElement(r.target, 1), '') AS metric_key,
           multiIf(r.variants = 1, tupleElement(r.target, 2), r.variants = 0, '未分类', '映射冲突') AS label
    FROM raw AS e
    ALL LEFT JOIN rules AS r
      ON e.surface = r.surface AND e.function_id = r.function_id AND e.action_id = r.action_id
), scoped AS
(
    SELECT member, label, mapping, metric_key,
           if(mapping = 'mapped' AND {mode:String} = 'merge', 'canonical', 'raw') AS grain,
           if(grain = 'canonical', '', src) AS surface_key,
           if(grain = 'canonical', toUInt16(0), fn) AS function_key,
           if(grain = 'canonical', toUInt16(0), act) AS action_key
    FROM tagged
)
SELECT grain, surface_key, function_key, action_key, mapping, metric_key,
       min(label) AS display_label, count() AS clicks, countIf(isNull(member)) AS anonymous_clicks,
       uniqExact(member) AS login_uv
FROM scoped
GROUP BY grain, surface_key, function_key, action_key, mapping, metric_key
ORDER BY display_label, grain, surface_key, function_key, action_key, metric_key
SETTINGS join_use_nulls = 0
