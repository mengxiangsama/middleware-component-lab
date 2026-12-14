SELECT p.id AS spu_id, MIN(s.mall_price) AS display_price
FROM spu p LEFT JOIN sku s
  ON s.spu_id=p.id AND s.mall_status=TRUE AND s.price_state='PUBLISHED'
GROUP BY p.id
ORDER BY p.id;
