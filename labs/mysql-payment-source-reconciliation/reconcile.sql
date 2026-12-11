WITH seen_success AS (
  SELECT p.source_name,p.local_ref,p.member_id,p.amount_minor,p.paid_at_utc,
         i.provider,i.merchant,i.provider_ref
  FROM source_payment p
  LEFT JOIN verified_identity i
    ON i.source_name=p.source_name AND i.local_ref=p.local_ref
   AND i.verified_at_utc < %(cutoff)s
  WHERE p.status='SUCCESS' AND p.seen_at_utc < %(cutoff)s
), grouped AS (
  SELECT provider,merchant,provider_ref,COUNT(*) AS observations,
         COUNT(DISTINCT member_id) AS members,MIN(member_id) AS member_id,
         COUNT(DISTINCT amount_minor) AS amounts,MIN(amount_minor) AS amount_minor,
         COUNT(*)-COUNT(paid_at_utc) AS missing_paid_at,
         COUNT(DISTINCT paid_at_utc) AS payment_times,MIN(paid_at_utc) AS paid_at_utc
  FROM seen_success WHERE provider IS NOT NULL
  GROUP BY provider,merchant,provider_ref
), adjudicated AS (
  SELECT *,
         CASE WHEN members<>1 OR amounts<>1 OR payment_times>1 THEN 'CONFLICT'
              WHEN missing_paid_at<>0 THEN 'MISSING_PAID_TIME'
              ELSE 'CONFIRMED' END AS result
  FROM grouped
)
SELECT result,provider,merchant,provider_ref,NULL AS source_name,NULL AS local_ref,observations,
       CASE WHEN result='CONFIRMED' THEN member_id END AS member_id,
       CASE WHEN result='CONFIRMED' THEN amount_minor END AS amount_minor,
       CASE WHEN result='CONFIRMED' THEN paid_at_utc END AS paid_at_utc
FROM adjudicated
UNION ALL
SELECT 'UNMAPPED',NULL,NULL,NULL,source_name,local_ref,1,NULL,NULL,NULL
FROM seen_success WHERE provider IS NULL
ORDER BY result, provider, merchant, provider_ref, source_name, local_ref
