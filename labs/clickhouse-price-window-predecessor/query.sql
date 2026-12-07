WITH
    toDateTime64('2026-12-07 09:00:00', 3, 'Asia/Shanghai') AS starts,
    toDateTime64('2026-12-07 10:00:00', 3, 'Asia/Shanghai') AS ends,
    previous AS (
        SELECT sku, argMax(tuple(at, source_seq, price), tuple(at, source_seq)) AS last
        FROM offers
        WHERE at < starts
        GROUP BY sku
    ),
    inputs AS (
        SELECT sku, last.1 AS at, last.2 AS source_seq, last.3 AS price FROM previous
        UNION ALL
        SELECT sku, at, source_seq, price FROM offers WHERE at >= starts AND at < ends
    ),
    changes AS (
        SELECT sku, at, source_seq, price,
               lagInFrame(toNullable(price), 1) OVER (
                   PARTITION BY sku ORDER BY at, source_seq
                   ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
               ) AS preceding_price
        FROM inputs
    )
SELECT sku, source_seq,
       toDecimalString(price, 4) AS price_text,
       toDecimalString(preceding_price, 4) AS previous_text,
       toDecimalString(price - preceding_price, 4) AS change_text
FROM changes
WHERE at >= starts AND at < ends
ORDER BY sku, at, source_seq
