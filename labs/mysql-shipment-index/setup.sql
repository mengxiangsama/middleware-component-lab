CREATE TABLE shipment_history (
    id INT PRIMARY KEY,
    shop_id INT NOT NULL,
    shipped_at DATETIME NOT NULL,
    freight_cents INT NOT NULL
) ENGINE=InnoDB;

SET SESSION cte_max_recursion_depth = 22000;

INSERT INTO shipment_history (id, shop_id, shipped_at, freight_cents)
WITH RECURSIVE shipment_numbers AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM shipment_numbers WHERE n < 20000
)
SELECT n, MOD(n, 50) + 1,
       DATE_ADD('2026-12-01 00:00:00', INTERVAL n MINUTE),
       MOD(n, 3000)
FROM shipment_numbers;

ANALYZE TABLE shipment_history;
