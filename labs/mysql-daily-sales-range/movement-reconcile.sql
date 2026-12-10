-- No date filter: the business-effective date of these successful facts is unknown.
SELECT movement_kind,COUNT(*) AS unknown_count,SUM(amount_cent) AS unallocated_cent
FROM money_movement
WHERE source_scope=%s AND result_state='SUCCESS' AND effective_utc_ms IS NULL
GROUP BY movement_kind ORDER BY movement_kind;
