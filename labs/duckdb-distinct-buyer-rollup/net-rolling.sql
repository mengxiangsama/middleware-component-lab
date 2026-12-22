-- paid_windows is the original rolling.sql result, embedded by net_rolling.py.
-- The optional third parameter is a common refund cutoff, inclusive.
WITH windows AS (
    SELECT as_of, as_of - 6 AS first_paid_day,
           coalesce(CAST(? AS DATE), as_of) AS through_day
    FROM paid_windows
), required_days AS (
    SELECT as_of, unnest(generate_series(first_paid_day, through_day, INTERVAL 1 DAY))::DATE AS refund_day
    FROM windows
), confirmed AS (
    SELECT refund_id, order_id, refund_day, amount_cents FROM refund_fact
    WHERE state = 'SUCCESS' AND refund_day <= (SELECT max(through_day) FROM windows)
), expected AS (
    SELECT refund_id, order_id, refund_day, amount_cents FROM approved_refund
    WHERE refund_day <= (SELECT max(through_day) FROM windows)
), mismatches AS (
    -- A moved refund must be checked on both dates, including moves across a cutoff.
    SELECT DISTINCT coalesce(f.refund_day, a.refund_day) AS refund_day
    FROM confirmed f FULL OUTER JOIN expected a USING (refund_day, refund_id)
    WHERE f.refund_id IS NULL OR a.refund_id IS NULL
       OR f.order_id <> a.order_id OR f.amount_cents <> a.amount_cents
), approved_counts AS (
    SELECT refund_day, count(*) AS n FROM expected GROUP BY refund_day
), by_order_day AS (
    SELECT order_id, refund_day, sum(amount_cents) AS cents
    FROM confirmed GROUP BY order_id, refund_day
), running AS (
    SELECT order_id, refund_day, sum(cents) OVER (
        PARTITION BY order_id ORDER BY refund_day ROWS UNBOUNDED PRECEDING
    ) AS refunded
    FROM by_order_day
), invalid_days AS (
    -- Validate against the full original order catalog, including older payments.
    SELECT DISTINCT r.refund_day
    FROM running r
    LEFT JOIN payment_order p USING (order_id)
    LEFT JOIN approved_paid a USING (order_id)
    WHERE p.order_id IS NULL OR p.status <> 'PAID' OR a.order_id IS NULL
       OR a.paid_day <> p.paid_day OR a.amount_cents <> p.amount_cents
       OR a.member_id IS DISTINCT FROM p.member_id OR a.channel IS DISTINCT FROM p.channel
       OR r.refund_day < p.paid_day OR r.refunded > p.amount_cents
), failures AS (
    SELECT d.as_of, d.refund_day
    FROM required_days d
    LEFT JOIN refund_day_seal s USING (refund_day)
    LEFT JOIN approved_counts c USING (refund_day)
    LEFT JOIN mismatches m USING (refund_day)
    LEFT JOIN invalid_days i USING (refund_day)
    WHERE s.refund_day IS NULL OR s.expected_refunds <> coalesce(c.n, 0)
       OR m.refund_day IS NOT NULL OR i.refund_day IS NOT NULL
    UNION
    -- A malformed refund before the lookback must not disappear when its order is in scope.
    SELECT w.as_of, r.refund_day
    FROM windows w JOIN payment_order p ON p.paid_day BETWEEN w.first_paid_day AND w.as_of
    JOIN (SELECT order_id, refund_day FROM confirmed
          UNION ALL SELECT order_id, refund_day FROM expected) r ON p.order_id = r.order_id
    WHERE p.status = 'PAID' AND r.refund_day < w.first_paid_day
), pending AS (
    SELECT as_of, list(refund_day ORDER BY refund_day) AS pending_refund_days
    FROM failures GROUP BY as_of
), valid AS (
    SELECT w.* FROM windows w JOIN paid_windows g USING (as_of)
    LEFT JOIN pending p USING (as_of)
    WHERE len(g.pending_days) = 0 AND p.as_of IS NULL
), balances AS (
    -- Freeze the payment interval first. A later cutoff extends only the refund interval.
    SELECT w.as_of, p.order_id, p.member_id, p.paid_day,
           p.amount_cents - coalesce(sum(r.cents), 0) AS net_cents
    FROM valid w JOIN payment_order p ON p.paid_day BETWEEN w.first_paid_day AND w.as_of
    LEFT JOIN by_order_day r ON p.order_id = r.order_id AND r.refund_day <= w.through_day
    WHERE p.status = 'PAID'
    GROUP BY w.as_of, p.order_id, p.member_id, p.paid_day, p.amount_cents
), by_member AS (
    SELECT as_of, member_id, count(*) AS orders, count(DISTINCT paid_day) AS buying_days,
           sum(net_cents) AS cents
    FROM balances WHERE net_cents > 0
    GROUP BY as_of, member_id
), totals AS (
    SELECT w.as_of, coalesce(sum(m.orders), 0) AS net_orders,
           coalesce(sum(m.cents), 0) AS net_cents, count(m.member_id) AS net_buyers,
           count(m.member_id) FILTER (WHERE m.orders >= 2) AS net_multi_order_buyers,
           count(m.member_id) FILTER (WHERE m.buying_days >= 2) AS net_repeat_day_buyers
    FROM valid w LEFT JOIN by_member m USING (as_of) GROUP BY w.as_of
)
SELECT w.as_of, w.through_day, g.pending_days AS pending_paid_days,
       coalesce(p.pending_refund_days, []::DATE[]) AS pending_refund_days,
       g.paid_orders, g.paid_cents, g.buyers, g.multi_order_buyers, g.repeat_day_buyers,
       t.net_orders, t.net_cents, t.net_buyers, t.net_multi_order_buyers, t.net_repeat_day_buyers
FROM windows w JOIN paid_windows g USING (as_of)
LEFT JOIN pending p USING (as_of) LEFT JOIN totals t USING (as_of)
ORDER BY w.as_of;
