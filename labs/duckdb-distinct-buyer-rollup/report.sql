SELECT
    GROUPING_ID(channel) AS row_kind,
    channel,
    count(*) AS paid_orders,
    count(DISTINCT member_id) AS distinct_members,
    sum(amount_cents) AS paid_cents
FROM payment_order
WHERE paid_day = CAST(? AS DATE)
  AND status = 'PAID'
GROUP BY GROUPING SETS ((channel), ())
ORDER BY row_kind, channel NULLS LAST;
