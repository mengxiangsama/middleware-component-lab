-- The input is the list of cancellations to check, one per original debit.
-- A wallet represents one asset. All values are integer smallest units.
WITH requested AS (
    SELECT wallet_id, original_debit_id, coverage_confirmed
    FROM wallet_cancel_target
),
credits AS (
    SELECT r.wallet_id, r.original_debit_id,
           COUNT(*) AS credit_count, SUM(c.units) AS credited_units
    FROM requested r
    JOIN wallet_entry c
      ON c.wallet_id = r.wallet_id
     AND c.reverses_entry_id = r.original_debit_id
     AND c.entry_type = 'REVERSAL' AND c.entry_status = 'POSTED'
    GROUP BY r.wallet_id, r.original_debit_id
)
SELECT r.wallet_id, r.original_debit_id,
       d.units AS debited_units,
       COALESCE(c.credit_count, 0) AS credit_count,
       COALESCE(c.credited_units, 0) AS credited_units,
       CASE WHEN r.coverage_confirmed = 1
            THEN COALESCE(c.credited_units, 0) - d.units
       END AS difference_units,
       CASE
           WHEN d.entry_id IS NULL THEN 'ORIGINAL_UNVERIFIED'
           WHEN r.coverage_confirmed = 0 THEN 'WINDOW_OPEN'
           WHEN c.credit_count IS NULL THEN 'NO_POSTED_REVERSAL'
           WHEN c.credited_units < d.units THEN 'SHORT'
           WHEN c.credited_units > d.units THEN 'EXCESS'
           ELSE 'MATCHED'
       END AS amount_status,
       COALESCE(c.credit_count, 0) > 1 AS duplicate_credit
FROM requested r
LEFT JOIN wallet_entry d
  ON d.wallet_id = r.wallet_id AND d.entry_id = r.original_debit_id
 AND d.entry_type = 'REDEEM_DEBIT' AND d.entry_status = 'POSTED'
LEFT JOIN credits c
  ON c.wallet_id = r.wallet_id AND c.original_debit_id = r.original_debit_id
ORDER BY r.wallet_id, r.original_debit_id
