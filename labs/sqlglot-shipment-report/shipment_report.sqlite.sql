SELECT
    STRFTIME('%Y-%m-%d', shipped_at) AS [report day],
    warehouse,
    COUNT(*) AS shipments,
    SUM(COALESCE(freight_fen, 0)) AS total_freight_fen
FROM shipments
WHERE status = 'SHIPPED'
GROUP BY 1, 2
ORDER BY 1, 2
