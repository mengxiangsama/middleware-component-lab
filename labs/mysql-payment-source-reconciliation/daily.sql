-- Replace the marker with the local, fixed reconcile.sql text (not user input).
-- Bind cutoff, start and end as values. Scope matches the full input snapshot
-- for unresolved counts; it is not possible to assign every issue to one day.
WITH checked_payments AS (
  /* reconciliation-query */
), tagged AS (
  SELECT *,
         result='CONFIRMED' AND paid_at_utc >= %(start)s AND paid_at_utc < %(end)s AS in_day
  FROM checked_payments
)
SELECT COALESCE(SUM(CASE WHEN in_day THEN amount_minor ELSE 0 END),0) AS verified_minor,
       COUNT(CASE WHEN in_day THEN 1 END) AS verified_payments,
       COUNT(DISTINCT CASE WHEN in_day THEN member_id END) AS verified_members,
       COUNT(CASE WHEN result='UNMAPPED' THEN 1 END) AS unmapped_observations,
       COUNT(CASE WHEN result='CONFLICT' THEN 1 END) AS conflicting_identifiers,
       COUNT(CASE WHEN result='MISSING_PAID_TIME' THEN 1 END) AS missing_time_identifiers
FROM tagged
