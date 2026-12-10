-- Arguments: start business date, exclusive end date, exclusive UTC ingestion cutoff.
WITH args AS (
    SELECT CAST(%s AS DATE) AS from_day, CAST(%s AS DATE) AS until_day,
           CAST(%s AS DATETIME(6)) AS cutoff_utc
),
all_payments AS (
    SELECT member_id, 'draw' AS product, paid_at_utc, recorded_at_utc, status, amount_cent
    FROM lab_firstpay.draw_payment
    UNION ALL
    SELECT member_id, 'mall', paid_at_utc, recorded_at_utc, status, amount_cent
    FROM lab_firstpay.mall_payment
),
qualified AS (
    SELECT p.member_id, p.product,
           DATE(CONVERT_TZ(p.paid_at_utc, '+00:00', '+08:00')) AS paid_day
    FROM all_payments p CROSS JOIN args a
    WHERE p.status='PAID' AND p.amount_cent>0 AND p.member_id IS NOT NULL
      AND p.paid_at_utc IS NOT NULL AND p.recorded_at_utc<a.cutoff_utc
),
ranked AS (
    SELECT *,
           MIN(paid_day) OVER (PARTITION BY member_id) AS first_site_day,
           MIN(paid_day) OVER (PARTITION BY member_id, product) AS first_product_day
    FROM qualified
)
SELECT d.day_local,
       COUNT(DISTINCT r.member_id) AS paying_members,
       COUNT(DISTINCT CASE WHEN r.paid_day=r.first_site_day THEN r.member_id END) AS first_site,
       COUNT(DISTINCT CASE WHEN r.product='draw' AND r.paid_day=r.first_product_day
                           THEN r.member_id END) AS first_draw,
       COUNT(DISTINCT CASE WHEN r.product='mall' AND r.paid_day=r.first_product_day
                           THEN r.member_id END) AS first_mall,
       COUNT(DISTINCT CASE WHEN d.day_local=m.signup_day THEN r.member_id END) AS signup_day_payers
FROM lab_firstpay.calendar d
CROSS JOIN args a
LEFT JOIN ranked r ON r.paid_day=d.day_local
LEFT JOIN lab_firstpay.members m ON m.member_id=r.member_id
WHERE d.day_local>=a.from_day AND d.day_local<a.until_day
GROUP BY d.day_local ORDER BY d.day_local;
