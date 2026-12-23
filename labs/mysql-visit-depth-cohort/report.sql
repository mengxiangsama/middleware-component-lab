WITH cohort AS (
  SELECT tenant, visit_id, member_id, entered_utc
  FROM home_entry
  WHERE tenant = %s AND entered_utc >= %s AND entered_utc < %s
), depth_per_visit AS (
  SELECT e.tenant, e.visit_id, e.member_id, MAX(s.screen_no) AS deepest,
         MAX(CASE WHEN s.screen_no = 6 THEN 1 ELSE 0 END) AS has_screen6
  FROM cohort e
  LEFT JOIN home_screen s ON s.tenant = e.tenant AND s.visit_id = e.visit_id
                         AND s.sampled_utc >= e.entered_utc
                         AND s.sampled_utc < e.entered_utc + INTERVAL 30 MINUTE
  GROUP BY e.tenant, e.visit_id, e.member_id
)
SELECT COUNT(*) AS visits,
       COUNT(DISTINCT member_id) AS login_uv,
       COUNT(CASE WHEN member_id IS NULL THEN 1 END) AS guest_visits,
       COUNT(CASE WHEN deepest >= 6 THEN 1 END) AS reached6_visits,
       COUNT(CASE WHEN deepest >= 7 THEN 1 END) AS reached7_visits,
       COUNT(CASE WHEN has_screen6 = 1 THEN 1 END) AS logged6_visits,
       COUNT(DISTINCT CASE WHEN deepest >= 6 THEN member_id END) AS reached6_login_uv,
       COUNT(CASE WHEN deepest >= 6 AND member_id IS NULL THEN 1 END) AS reached6_guest_visits
FROM depth_per_visit
