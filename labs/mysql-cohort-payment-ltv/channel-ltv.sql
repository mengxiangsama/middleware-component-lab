-- Input dates are already normalized to the business timezone.
WITH
requested AS (
    SELECT scope_id, channel_code
    FROM report_scope
    WHERE scope_id = %(scope)s
),
grid AS (
    SELECT c.day, r.scope_id, h.n
    FROM calendar_day c CROSS JOIN requested r
    CROSS JOIN JSON_TABLE('[1,2,3,4,5,6,7,14,30,60,90,120]',
                          '$[*]' COLUMNS(n INT PATH '$')) h
    WHERE c.day >= %(start)s AND c.day < %(end)s
),
members AS (
    SELECT s.member_id, s.signup_day AS day, r.scope_id
    FROM signup s
    JOIN requested r ON
        r.scope_id = 'ALL'
        OR (r.scope_id = 'UNATTRIBUTED' AND s.channel IS NULL)
        OR (r.scope_id NOT IN ('ALL','UNATTRIBUTED') AND s.channel = r.channel_code)
    WHERE s.signup_day >= %(start)s AND s.signup_day < %(end)s
),
sizes AS (
    SELECT scope_id, day, COUNT(*) AS users
    FROM members GROUP BY scope_id, day
),
coverage AS (
    SELECT g.scope_id, g.day, g.n, COUNT(p.day) AS closed_days
    FROM grid g LEFT JOIN payment_closed p
       ON p.day >= g.day AND p.day < DATE_ADD(g.day, INTERVAL g.n DAY)
    GROUP BY g.scope_id, g.day, g.n
),
spend AS (
    SELECT g.scope_id, g.day, g.n, SUM(p.cents) AS cents
    FROM grid g
    JOIN members m ON m.day = g.day AND m.scope_id = g.scope_id
    JOIN valid_payment p ON p.member_id = m.member_id
       AND p.day >= g.day AND p.day < DATE_ADD(g.day, INTERVAL g.n DAY)
    GROUP BY g.scope_id, g.day, g.n
),
states AS (
    SELECT g.scope_id, g.day, g.n,
           CASE WHEN rc.day IS NOT NULL THEN COALESCE(z.users,0) END AS signup_users,
           CASE WHEN rc.day IS NULL THEN 'REG_PENDING'
                WHEN COALESCE(z.users,0) = 0 THEN 'NO_SIGNUPS'
                WHEN v.closed_days <> g.n THEN 'PAY_PENDING'
                ELSE 'READY' END AS ltv_state,
           COALESCE(s.cents,0) AS cents
    FROM grid g
    LEFT JOIN signup_closed rc ON rc.day = g.day
    LEFT JOIN sizes z ON z.scope_id = g.scope_id AND z.day = g.day
    LEFT JOIN coverage v ON v.scope_id = g.scope_id AND v.day = g.day AND v.n = g.n
    LEFT JOIN spend s ON s.scope_id = g.scope_id AND s.day = g.day AND s.n = g.n
)
SELECT scope_id, day, n, signup_users, ltv_state,
       CASE WHEN ltv_state = 'READY' THEN cents WHEN ltv_state = 'NO_SIGNUPS' THEN 0 END AS spend_cents,
       CASE WHEN ltv_state = 'READY'
            THEN ROUND(CAST(cents AS DECIMAL(30,8)) / (100 * signup_users),2) END AS ltv_yuan
FROM states ORDER BY day, n, scope_id
