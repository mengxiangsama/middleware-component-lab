-- Parameters: business day start, next day start, acquisition channel.
-- Eligible history is already deduplicated. Do not prefilter the member join.
WITH first_draw AS (
    SELECT member_id, MIN(paid_at) AS first_at
    FROM payment
    WHERE category='DRAW' AND successful=1 AND paid_at < %(end)s
    GROUP BY member_id
), classified AS (
    SELECT p.payment_id, p.cents,
           CASE WHEN m.acquisition_channel IS NULL THEN 'PENDING'
                WHEN m.acquisition_channel = %(channel)s THEN 'IN_SCOPE'
                ELSE 'EXCLUDED' END AS scope,
           f.first_at >= %(start)s AS first_day
    FROM payment p
    LEFT JOIN member_dimension m ON m.member_id=p.member_id
    JOIN first_draw f ON f.member_id=p.member_id
    WHERE p.category='DRAW' AND p.successful=1
      AND p.paid_at >= %(start)s AND p.paid_at < %(end)s
)
SELECT COALESCE(SUM(cents),0) AS known_paid_cents,
       COALESCE(SUM(CASE WHEN scope='IN_SCOPE' THEN cents ELSE 0 END),0) AS in_scope_cents,
       COALESCE(SUM(CASE WHEN scope='PENDING' THEN cents ELSE 0 END),0) AS pending_cents,
       COALESCE(SUM(CASE WHEN scope='EXCLUDED' THEN cents ELSE 0 END),0) AS excluded_cents,
       COALESCE(SUM(CASE WHEN scope='IN_SCOPE' AND first_day THEN cents ELSE 0 END),0)
           AS confirmed_first_day_cents
FROM classified
