WITH next_batch AS (
    SELECT id
    FROM shipment_pending
    WHERE done_at IS NULL
    ORDER BY id
    LIMIT %(limit)s
    FOR UPDATE SKIP LOCKED
), finished AS (
    UPDATE shipment_pending q
       SET done_at = clock_timestamp()
      FROM next_batch n
     WHERE q.id = n.id
    RETURNING q.id, q.parcels
)
INSERT INTO shipment_local_receipt(id, parcels)
SELECT id, parcels FROM finished
RETURNING id;
