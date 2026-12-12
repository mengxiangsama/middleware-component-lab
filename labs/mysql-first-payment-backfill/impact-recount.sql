-- Parameter: immutable canonical payment ID returned by the ingest transaction.
-- This reads current first-day facts under one statement snapshot, not a historic version.
SELECT i.scope_key, i.day_local, COUNT(f.member_id) AS first_payers
FROM first_day_impact AS i
LEFT JOIN member_first_day AS f
  ON f.scope_key=i.scope_key AND f.day_local=i.day_local
WHERE i.payment_id=%s
GROUP BY i.scope_key, i.day_local
ORDER BY CAST(i.scope_key AS CHAR), i.day_local;
