-- Full snapshots only. A partial event must be resolved upstream first.
WITH revisions AS
(
    SELECT shop, shipment, revision,
           uniqExact(tuple(status, tracking)) AS alternatives,
           any(tuple(status, tracking)) AS snapshot
    FROM tracking_raw
    GROUP BY shop, shipment, revision
),
latest AS
(
    SELECT shop, shipment, max(revision) AS latest_revision,
           argMax(tuple(alternatives, snapshot), revision) AS current
    FROM revisions
    GROUP BY shop, shipment
)
SELECT shop, shipment, latest_revision AS revision,
       if(tupleElement(current, 1) = 1,
          tupleElement(tupleElement(current, 2), 1), 'CONFLICT') AS status,
       if(tupleElement(current, 1) = 1,
          tupleElement(tupleElement(current, 2), 2), CAST(NULL AS Nullable(String))) AS tracking
FROM latest
ORDER BY shop, shipment
