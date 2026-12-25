-- Compare full histories before filtering either side to the requested days.
WITH facts AS (
    SELECT 1 AS snapshot_id, a.person_id, p.product, p.paid_at
    FROM valid_payments_at($1) p JOIN identities_at($1) a USING (member_id)
    WHERE p.status = 'PAID'
    UNION ALL
    SELECT 2, a.person_id, p.product, p.paid_at
    FROM valid_payments_at($2) p JOIN identities_at($2) a USING (member_id)
    WHERE p.status = 'PAID'
),
firsts AS (
    SELECT snapshot_id, person_id, timezone('Asia/Shanghai', paid_at)::DATE AS first_day,
           CASE WHEN min(product) = max(product) THEN min(product)
                ELSE 'pending' END AS bucket
    FROM (
        SELECT * FROM facts
        QUALIFY paid_at = min(paid_at) OVER (PARTITION BY snapshot_id, person_id)
    ) t
    GROUP BY snapshot_id, person_id, paid_at
)
SELECT person_id, b.first_day, b.bucket, a.first_day, a.bucket
FROM (SELECT * FROM firsts WHERE snapshot_id = 1) b
FULL OUTER JOIN (SELECT * FROM firsts WHERE snapshot_id = 2) a USING (person_id)
WHERE (b.first_day IS DISTINCT FROM a.first_day OR b.bucket IS DISTINCT FROM a.bucket)
  AND ((b.first_day >= $3 AND b.first_day < $4)
    OR (a.first_day >= $3 AND a.first_day < $4))
ORDER BY person_id;
