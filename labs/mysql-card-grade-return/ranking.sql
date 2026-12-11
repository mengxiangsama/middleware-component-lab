-- Inputs are UTC timestamps for a half-open reporting window [start, end).
-- A grade_key is a normalized grading-company + grade identifier, not a label.
WITH ranked AS (
    SELECT sale_id, card_id, grade_key, headline, sale_utc, price,
           CASE WHEN sale_utc < %(start)s THEN 'PRIOR' ELSE 'CURRENT' END AS phase,
           ROW_NUMBER() OVER (
               PARTITION BY card_id, grade_key, (sale_utc < %(start)s)
               ORDER BY sale_utc DESC, sale_id DESC
           ) AS rn
    FROM card_sale
    WHERE market_key = %(market)s AND currency = %(currency)s
      AND grade_key IS NOT NULL AND price > 0 AND status = 'COMPLETE'
      AND sale_utc < %(end)s
),
picked AS (
    SELECT cur.card_id, cur.grade_key, cur.sale_id AS latest_id, cur.headline,
           prior.sale_id AS prior_id, prior.price AS prior_price, cur.price AS latest_price,
           ROUND((cur.price - prior.price) * 100 / prior.price, 2) AS display_pct,
           CASE WHEN cur.price < %(mid_min)s THEN 'LOW'
                WHEN cur.price < %(high_min)s THEN 'MID' ELSE 'HIGH' END AS band
    FROM ranked cur
    LEFT JOIN ranked prior ON prior.card_id = cur.card_id
      AND prior.grade_key = cur.grade_key AND prior.phase = 'PRIOR' AND prior.rn = 1
    WHERE cur.phase = 'CURRENT' AND cur.rn = 1
)
SELECT card_id, grade_key, latest_id, headline, prior_id, prior_price, latest_price,
       display_pct, band
FROM picked
WHERE %(band)s IS NULL OR band = %(band)s
ORDER BY display_pct IS NULL, display_pct DESC, card_id, grade_key
