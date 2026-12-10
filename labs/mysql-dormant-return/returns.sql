WITH input AS (
  SELECT CAST(%(day)s AS DATE) AS report_day
),
daily AS (
  SELECT v.member_id, v.biz_day, MIN(v.visited_at) AS first_visit
  FROM visits v CROSS JOIN input i
  WHERE v.biz_day <= i.report_day
  GROUP BY v.member_id, v.biz_day
),
history AS (
  SELECT d.*, LAG(biz_day) OVER (PARTITION BY member_id ORDER BY biz_day) AS previous_day
  FROM daily d
),
coverage AS (
  SELECT i.report_day,
         (SELECT COUNT(*) FROM close_day c
          WHERE c.biz_day BETWEEN i.report_day - INTERVAL 30 DAY AND i.report_day
                AND c.visits_closed = 1) = 31 AS visit_ready,
         COALESCE((SELECT c.payments_closed FROM close_day c
                   WHERE c.biz_day = i.report_day), 0) AS payment_ready
  FROM input i
)
SELECT h.member_id, h.previous_day, c.visit_ready, c.payment_ready,
       CASE
         WHEN h.member_id IS NULL THEN NULL
         WHEN NOT c.visit_ready THEN 'PENDING_VISITS'
         WHEN h.previous_day IS NULL THEN 'NO_PROVEN_PREVIOUS_VISIT'
         WHEN DATEDIFF(h.biz_day,h.previous_day) <= 30 THEN 'RECENT'
         WHEN NOT c.payment_ready THEN 'PENDING_PAYMENTS'
         WHEN EXISTS (SELECT 1 FROM captures p
                      WHERE p.member_id = h.member_id AND p.biz_day = h.biz_day
                            AND p.captured_at > h.first_visit AND p.amount_cent > 0)
           THEN 'RETURNED_PAID'
         ELSE 'RETURNED_NO_LATER_PAYMENT'
       END AS outcome
FROM coverage c LEFT JOIN history h ON h.biz_day = c.report_day
ORDER BY h.member_id
