-- Bind the first and last display dates, both inclusive.
WITH bounds AS (
    SELECT CAST(? AS DATE) AS first_day, CAST(? AS DATE) AS last_day
), ends AS (
    SELECT unnest(generate_series(first_day, last_day, INTERVAL 1 DAY))::DATE AS as_of
    FROM bounds
), window_days AS (
    SELECT as_of, as_of - i::INTEGER AS paid_day
    FROM ends CROSS JOIN range(7) AS offsets(i)
), paid AS (
    SELECT order_id, paid_day, channel, member_id, amount_cents
    FROM payment_order, bounds
    WHERE status = 'PAID' AND paid_day BETWEEN first_day - 6 AND last_day
), approved AS (
    SELECT order_id, paid_day, channel, member_id, amount_cents
    FROM approved_paid, bounds
    WHERE paid_day BETWEEN first_day - 6 AND last_day
), mismatches AS (
    -- Match the day as well as the order, so moving an order affects BOTH dates.
    SELECT DISTINCT coalesce(p.paid_day, a.paid_day) AS paid_day
    FROM paid p FULL OUTER JOIN approved a USING (paid_day, order_id)
    WHERE p.order_id IS NULL OR a.order_id IS NULL
       OR p.member_id IS DISTINCT FROM a.member_id
       OR p.channel IS DISTINCT FROM a.channel
       OR p.amount_cents <> a.amount_cents
), approved_counts AS (
    SELECT paid_day, count(*) AS n FROM approved GROUP BY paid_day
), coverage AS (
    SELECT w.as_of,
           list(w.paid_day ORDER BY w.paid_day) FILTER (
               WHERE s.paid_day IS NULL OR s.expected_orders <> coalesce(c.n, 0)
                  OR m.paid_day IS NOT NULL
           ) AS pending_days
    FROM window_days w
    LEFT JOIN day_seal s USING (paid_day)
    LEFT JOIN approved_counts c USING (paid_day)
    LEFT JOIN mismatches m USING (paid_day)
    GROUP BY w.as_of
), member_windows AS (
    SELECT w.as_of, p.member_id, count(*) AS orders,
           count(DISTINCT p.paid_day) AS buying_days, sum(p.amount_cents) AS cents
    FROM window_days w JOIN paid p USING (paid_day)
    GROUP BY w.as_of, p.member_id
), totals AS (
    -- The NULL group contributes money and orders but never a logged-in buyer.
    SELECT as_of, sum(orders) AS paid_orders, sum(cents) AS paid_cents,
           count(member_id) AS buyers,
           count(member_id) FILTER (WHERE orders >= 2) AS multi_order_buyers,
           count(member_id) FILTER (WHERE buying_days >= 2) AS repeat_day_buyers
    FROM member_windows
    GROUP BY as_of
)
SELECT c.as_of, coalesce(c.pending_days, []::DATE[]) AS pending_days,
       CASE WHEN c.pending_days IS NULL THEN coalesce(t.paid_orders, 0) END AS paid_orders,
       CASE WHEN c.pending_days IS NULL THEN coalesce(t.paid_cents, 0) END AS paid_cents,
       CASE WHEN c.pending_days IS NULL THEN coalesce(t.buyers, 0) END AS buyers,
       CASE WHEN c.pending_days IS NULL THEN coalesce(t.multi_order_buyers, 0) END AS multi_order_buyers,
       CASE WHEN c.pending_days IS NULL THEN coalesce(t.repeat_day_buyers, 0) END AS repeat_day_buyers
FROM coverage c LEFT JOIN totals t USING (as_of)
ORDER BY c.as_of;
