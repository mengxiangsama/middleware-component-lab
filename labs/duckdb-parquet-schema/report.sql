SELECT channel,
       count(*) AS order_count,
       sum(gross_cents) AS gross_cents,
       count(discount_cents) AS known_discounts,
       sum(discount_cents) AS known_discount_cents
FROM read_parquet(?, union_by_name = true)
GROUP BY channel
ORDER BY channel;
