WITH qualified AS (
    SELECT member_id, product, CAST(timezone('Asia/Shanghai', paid_at) AS DATE) AS paid_day
    FROM pay_event WHERE status='PAID'
),
ranked AS (
    SELECT *,
           min(paid_day) OVER (PARTITION BY member_id) AS first_any_day,
           min(paid_day) OVER (PARTITION BY member_id, product) AS first_product_day
    FROM qualified
)
SELECT p.paid_day,
       count(DISTINCT p.member_id) AS paying_members,
       count(DISTINCT p.member_id) FILTER (WHERE p.paid_day=p.first_any_day) AS first_overall,
       count(DISTINCT p.member_id) FILTER (WHERE p.product='draw' AND p.paid_day=p.first_product_day) AS first_draw,
       count(DISTINCT p.member_id) FILTER (WHERE p.product='mall' AND p.paid_day=p.first_product_day) AS first_mall,
       count(DISTINCT p.member_id) FILTER (WHERE p.paid_day=m.signup_day) AS signup_day_payers
FROM ranked p
LEFT JOIN members m USING (member_id)
WHERE p.paid_day >= CAST(? AS DATE) AND p.paid_day < CAST(? AS DATE)
GROUP BY p.paid_day ORDER BY p.paid_day;
