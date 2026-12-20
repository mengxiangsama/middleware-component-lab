SELECT GROUPING(channel_code) AS is_total,
       channel_code,
       COUNT(*) AS pv,
       COUNT(DISTINCT member_id) AS logged_in_uv,
       SUM(CASE WHEN member_id IS NULL THEN 1 ELSE 0 END) AS guest_pv
FROM homepage_visit
WHERE tenant = %s AND event_at >= %s AND event_at < %s
GROUP BY channel_code WITH ROLLUP
ORDER BY is_total, channel_code
