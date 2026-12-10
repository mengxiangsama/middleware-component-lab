-- Input days and millisecond timestamps already follow the agreed business clock.
WITH input AS (SELECT CAST(%(day)s AS DATE) AS report_day),
today AS (
  SELECT v.member_id, v.biz_day, MIN(v.visited_at) AS first_today
  FROM visits v JOIN input i ON v.biz_day=i.report_day
  GROUP BY v.member_id,v.biz_day
)
SELECT t.member_id,
       CASE
         WHEN s.signup_day IS NULL OR s.signup_day > t.biz_day THEN 'SIGNUP_UNKNOWN'
         WHEN EXISTS (SELECT 1 FROM visits v WHERE v.member_id=t.member_id
                        AND v.biz_day < t.biz_day) THEN 'OBSERVED_PRIOR_VISIT'
         WHEN DATEDIFF(t.biz_day,s.signup_day) <= 30 THEN 'TOO_SOON'
         WHEN (SELECT COUNT(*) FROM close_day c
               WHERE c.biz_day BETWEEN s.signup_day AND t.biz_day
                 AND c.visits_closed=1) <> DATEDIFF(t.biz_day,s.signup_day)+1
           THEN 'PENDING_SIGNUP_HISTORY'
         WHEN NOT EXISTS (SELECT 1 FROM close_day c
                          WHERE c.biz_day=t.biz_day AND c.payments_closed=1)
           THEN 'PENDING_PAYMENTS'
         WHEN EXISTS (SELECT 1 FROM captures p WHERE p.member_id=t.member_id
                      AND p.biz_day=t.biz_day AND p.captured_at>t.first_today AND p.amount_cent>0)
           THEN 'DELAYED_FIRST_VISIT_PAID'
         ELSE 'DELAYED_FIRST_VISIT_NO_LATER_PAYMENT'
       END AS outcome
FROM today t LEFT JOIN signup s ON s.member_id=t.member_id
ORDER BY t.member_id
