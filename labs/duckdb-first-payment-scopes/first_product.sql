-- Retain all products tied at a person's first qualifying instant.
WITH ranked AS (
    SELECT a.person_id, p.product, p.paid_at,
           dense_rank() OVER (PARTITION BY a.person_id ORDER BY p.paid_at) AS seq
    FROM valid_payments_at(?) p JOIN identities_at(?) a USING (member_id)
    WHERE p.status = 'PAID'
),
classified AS (
    SELECT person_id, timezone('Asia/Shanghai', paid_at)::DATE AS day,
           CASE WHEN count(DISTINCT product) = 1 THEN min(product)
                ELSE 'pending' END AS attribution
    FROM ranked
    WHERE seq = 1
    GROUP BY person_id, paid_at
),
calendar AS (
    SELECT d::DATE AS day FROM range(?::DATE, ?::DATE, INTERVAL 1 DAY) AS dates(d)
)
SELECT c.day, count(person_id) AS first_overall,
       count(*) FILTER (WHERE attribution = 'draw') AS draw_only,
       count(*) FILTER (WHERE attribution = 'mall') AS mall_only,
       count(*) FILTER (WHERE attribution = 'pending') AS pending
FROM calendar c LEFT JOIN classified USING (day)
GROUP BY c.day ORDER BY c.day;
