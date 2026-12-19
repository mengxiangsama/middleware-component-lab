WITH params AS (
    SELECT COALESCE(CAST(%(as_of)s AS DATETIME(6)), UTC_TIMESTAMP(6)) AS as_of
), wallet AS (
    SELECT c.issue_id, c.issued_at, c.expires_at, c.status,
           CASE
               WHEN c.status = 1 THEN 'USED'
               WHEN c.status = 0 AND c.expires_at IS NOT NULL AND c.expires_at <= p.as_of THEN 'EXPIRED'
               WHEN c.status = 0 THEN 'AVAILABLE'
               ELSE 'REVIEW'
           END AS display_status
    FROM coupon_issue AS c CROSS JOIN params AS p
    WHERE c.account_id = %(account)s
)
