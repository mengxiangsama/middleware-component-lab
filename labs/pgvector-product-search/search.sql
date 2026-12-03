WITH selected_product AS (
    SELECT embedding
    FROM catalog_product
    WHERE sku = :'source_sku'
      AND shop_id = :'shop_id'
      AND warehouse_id = :'warehouse_id'
      AND active
)
SELECT candidate.sku,
       candidate.title,
       round((candidate.embedding <=> selected_product.embedding)::numeric, 6) AS cosine_distance
FROM catalog_product AS candidate
CROSS JOIN selected_product
WHERE candidate.shop_id = :'shop_id'
  AND candidate.warehouse_id = :'warehouse_id'
  AND candidate.active
  AND candidate.sku <> :'source_sku'
ORDER BY candidate.embedding <=> selected_product.embedding, candidate.sku
LIMIT (:'top_k'::integer);
