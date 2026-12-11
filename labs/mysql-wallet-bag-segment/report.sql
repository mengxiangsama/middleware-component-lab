-- Closed, locally complete sources; a missing row on one side means zero.
-- Keep wallet and eligible inventory in the same ordinary SELECT.
WITH sources AS (
    SELECT member_id, available_points AS wallet_points, 0 AS bag_points
    FROM points_wallet
    UNION ALL
    SELECT member_id, 0, convertible_points
    FROM bag_item
    WHERE state = 'AVAILABLE' AND convertible_points > 0
),
totals AS (
    SELECT member_id, SUM(wallet_points) AS wallet_points,
           SUM(bag_points) AS bag_points
    FROM sources
    GROUP BY member_id
)
SELECT member_id, wallet_points, bag_points,
       wallet_points + bag_points AS total_points,
       wallet_points + bag_points > %(threshold)s AS qualifies
FROM totals
ORDER BY member_id
