WITH m AS (
    SELECT account, waybill, count(*) AS n
    FROM manifest GROUP BY account, waybill
), f AS (
    SELECT account, waybill, count(*) AS n
    FROM fees GROUP BY account, waybill
)
SELECT account, waybill, coalesce(m.n, 0) AS manifest_rows, coalesce(f.n, 0) AS fee_rows
FROM m FULL OUTER JOIN f USING (account, waybill)
WHERE coalesce(m.n, 0) <> 1 OR coalesce(f.n, 0) <> 1
ORDER BY account, waybill
