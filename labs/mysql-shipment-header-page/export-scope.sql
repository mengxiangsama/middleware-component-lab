-- policy is validated by the caller: known, include_unknown_channel, or audit.
WITH classified AS (
  SELECT s.id,
         CASE
           WHEN s.member_id IS NULL THEN 'UNKNOWN_BUYER'
           WHEN EXISTS (SELECT 1 FROM anchor_member a
                        WHERE a.tenant_id=s.tenant_id AND a.member_id=s.member_id)
             THEN 'ANCHOR'
           WHEN g.id IS NULL THEN 'GIFT_NOT_FOUND'
           WHEN g.channel IS NULL THEN 'UNKNOWN_CHANNEL'
           WHEN g.channel IN (8,9) THEN 'BLOCKED_CHANNEL'
           ELSE 'READY'
         END AS decision
  FROM shipment s
  LEFT JOIN gift g ON g.tenant_id=s.tenant_id AND g.id=s.gift_id
  WHERE s.tenant_id=%(tenant)s AND s.delivery_type=%(type)s
)
SELECT id, decision FROM classified
WHERE (decision='READY' AND %(policy)s IN ('known','include_unknown_channel'))
   OR (decision IN ('GIFT_NOT_FOUND','UNKNOWN_CHANNEL') AND %(policy)s='include_unknown_channel')
   OR %(policy)s='audit'
ORDER BY id
