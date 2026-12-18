-- Same result contract as close.sql: one row on success, none on a stale candidate.
SELECT 1 WHERE close_expired(%(order_id)s, %(as_of)s);
