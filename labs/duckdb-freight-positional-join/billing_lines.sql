-- Run in a fresh connection with the two VARCHAR staging tables from verify_lines.py.
-- A charge and a credit share one line ID namespace within an account.
CREATE TEMP VIEW lines AS
SELECT DISTINCT account, waybill, line_id, kind, fee, original_id, cents
FROM raw_lines;

CREATE TEMP VIEW amounts AS
SELECT *, try_cast(cents AS BIGINT) AS amount
FROM lines;

CREATE TEMP VIEW ticket AS
SELECT account, waybill, count(*) AS n,
       sum(CASE WHEN kind = 'CHARGE' THEN amount ELSE 0 END) AS charged,
       sum(CASE WHEN kind = 'CREDIT' THEN amount ELSE 0 END) AS credited
FROM amounts
GROUP BY account, waybill;

-- Each issue identifies a line or a waybill. The caller rejects the whole batch.
CREATE TEMP VIEW issues AS
SELECT 'empty_batch' AS reason, NULL::VARCHAR AS account, NULL::VARCHAR AS item
WHERE NOT EXISTS (SELECT 1 FROM control)
UNION ALL
SELECT 'invalid_control', account, waybill FROM control
WHERE NOT coalesce(
    regexp_full_match(account, '[A-Za-z0-9_-]+')
    AND regexp_full_match(waybill, '[A-Za-z0-9_-]+')
    AND regexp_full_match(warehouse, '[A-Za-z0-9_-]+')
    AND regexp_full_match(line_count, '[1-9][0-9]{0,14}')
    AND regexp_full_match(gross_cents, '[1-9][0-9]{0,14}')
    AND regexp_full_match(credit_cents, '0|[1-9][0-9]{0,14}'), false)
UNION ALL
SELECT 'duplicate_waybill', account, waybill FROM control
GROUP BY account, waybill HAVING count(*) > 1
UNION ALL
SELECT 'invalid_line', account, line_id FROM lines
WHERE NOT coalesce(
    regexp_full_match(account, '[A-Za-z0-9_-]+')
    AND regexp_full_match(waybill, '[A-Za-z0-9_-]+')
    AND regexp_full_match(line_id, '[A-Za-z0-9_-]+')
    AND fee IN ('BASE', 'FUEL')
    AND regexp_full_match(cents, '[1-9][0-9]{0,14}')
    AND ((kind = 'CHARGE' AND original_id IS NULL)
      OR (kind = 'CREDIT' AND regexp_full_match(original_id, '[A-Za-z0-9_-]+'))), false)
UNION ALL
SELECT 'line_conflict', account, line_id FROM lines
GROUP BY account, line_id HAVING count(*) > 1
UNION ALL
SELECT 'bad_reference', c.account, c.line_id
FROM amounts c ANTI JOIN amounts b
  ON c.account = b.account AND c.original_id = b.line_id
 AND c.waybill = b.waybill AND c.fee = b.fee AND b.kind = 'CHARGE'
WHERE c.kind = 'CREDIT'
UNION ALL
SELECT 'over_credit', b.account, b.line_id
FROM amounts b JOIN amounts c
  ON b.account = c.account AND b.line_id = c.original_id
 AND b.waybill = c.waybill AND b.fee = c.fee
WHERE b.kind = 'CHARGE' AND c.kind = 'CREDIT'
GROUP BY b.account, b.line_id, b.amount
HAVING sum(c.amount) > b.amount
UNION ALL
SELECT 'ticket_mismatch', account, waybill
FROM control m FULL OUTER JOIN ticket t USING (account, waybill)
WHERE m.account IS NULL OR t.account IS NULL
   OR t.n IS DISTINCT FROM try_cast(m.line_count AS BIGINT)
   OR t.charged IS DISTINCT FROM try_cast(m.gross_cents AS BIGINT)
   OR t.credited IS DISTINCT FROM try_cast(m.credit_cents AS BIGINT);

-- No partial results, including when a different warehouse failed.
CREATE TEMP VIEW reconciled AS
SELECT account, waybill, warehouse, charged, credited, charged - credited AS net
FROM control JOIN ticket USING (account, waybill)
WHERE NOT EXISTS (SELECT 1 FROM issues);
