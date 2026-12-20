SELECT p.id,p.account,p.tracking
FROM staged_package p
LEFT JOIN shipment s ON s.account=p.account AND s.tracking=p.tracking
WHERE s.account IS NULL
ORDER BY p.id
