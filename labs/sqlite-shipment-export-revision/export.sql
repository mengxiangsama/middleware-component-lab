WITH ranked AS (
    SELECT parcel, revision, state, waybill,
           ROW_NUMBER() OVER (
               PARTITION BY account, parcel
               ORDER BY effective_ms DESC, revision DESC
           ) AS rn
    FROM shipment_status
    WHERE account = :account AND effective_ms <= :cutoff_ms
)
SELECT parcel, waybill, revision
FROM ranked
WHERE rn = 1 AND state = 'READY'
ORDER BY parcel;
