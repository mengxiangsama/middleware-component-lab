-- Input: a sealed batch of immutable page observations, before page/day filters.
WITH payloads AS (
    SELECT DISTINCT source_key, visit_occurrence_id,
           function_id, action_code, occurred_at, member_id
    FROM visit_inbox
), rejected AS (
    SELECT source_key, visit_occurrence_id
    FROM payloads
    GROUP BY source_key, visit_occurrence_id
    HAVING visit_occurrence_id IS NULL OR COUNT(*) > 1
)
SELECT 'ok' AS report_state, function_id, action_code, COUNT(*) AS pv,
       SUM(member_id IS NULL) AS guest_pv, COUNT(member_id) AS login_pv,
       COUNT(DISTINCT member_id) AS login_uv
FROM payloads
WHERE NOT EXISTS (SELECT 1 FROM rejected)
GROUP BY function_id, action_code
UNION ALL
SELECT 'blocked', NULL, NULL, NULL, NULL, NULL, NULL
WHERE EXISTS (SELECT 1 FROM rejected)
ORDER BY function_id, action_code;
