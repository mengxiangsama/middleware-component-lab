SELECT COUNT(*) AS pv, COUNT(DISTINCT member_id) AS logged_uv,
       COUNT(*) - COUNT(member_id) AS guest_pv
FROM visit
WHERE page = %s AND visited_at >= %s AND visited_at < %s
